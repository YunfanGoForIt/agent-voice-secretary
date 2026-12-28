from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Optional

from .config import Config
from .llm import SecretaryWriter
from .monitor import Completion
from .notify import Notifier
from .store import Store
from .tts import Speaker


class Pipeline:
    def __init__(self, config: Config, store: Store):
        self.config = config
        self.store = store
        self.writer = SecretaryWriter(config)
        self.speaker = Speaker(config)
        self.notifier = Notifier(config.notify_enabled)
        self.queue: queue.Queue = queue.Queue()
        self.thread: Optional[threading.Thread] = None
        self.running = False
        self.log = logging.getLogger("secretary.pipeline")

    def start(self) -> None:
        self.running = True
        self.thread = threading.Thread(target=self.run, name="secretary-pipeline", daemon=True)
        self.thread.start()

    def submit(self, completion: Completion) -> str:
        event = self.store.create_event(completion)
        event_id = event["id"]
        notified, error = self.notifier.send(
            f"{completion.source_name} 任务完成",
            completion.summary,
            completion.title,
        )
        self.store.update_event(event_id, notified=notified, error=error)
        self.queue.put((event_id, completion))
        self.log.info("completion_queued: %s notified=%s", completion.source, notified)
        return event_id

    def run(self) -> None:
        while self.running:
            try:
                item = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            event_id, completion = item
            try:
                self.process(event_id, completion)
            except Exception as error:
                code = getattr(error, "code", type(error).__name__)
                self.log.exception("completion_processing_failed: %s", code)
                try:
                    self.store.update_event(event_id, status="error", error=f"pipeline:{code}")
                except Exception:
                    self.log.exception("completion_error_persistence_failed")
            finally:
                self.queue.task_done()

    def process(self, event_id: str, completion: Completion) -> None:
        started = time.monotonic()
        self.store.update_event(event_id, status="briefing")
        briefing = self.writer.write(completion)
        self.store.update_event(
            event_id,
            status="ready",
            briefing=briefing["text"],
            llm_provider=briefing["provider"],
            llm_model=briefing["model"],
            prompt_tokens=briefing["prompt_tokens"],
            completion_tokens=briefing["completion_tokens"],
            total_tokens=briefing["total_tokens"],
            tokens_estimated=briefing["tokens_estimated"],
            fallback_used=briefing["fallback_used"],
            error=briefing["error"],
        )
        fallback_used = briefing["fallback_used"]
        error = briefing["error"]
        provider = ""
        model = ""
        chars = 0
        if self.config.speech_enabled:
            self.store.update_event(event_id, status="speaking")
            try:
                speech = self.speaker.speak(briefing["text"])
                provider = speech.provider
                model = speech.model
                chars = speech.chars
                if speech.cancelled:
                    self.store.update_event(
                        event_id,
                        status="cancelled",
                        tts_provider=provider,
                        tts_model=model,
                        tts_chars=chars,
                        fallback_used=fallback_used,
                        error=error,
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )
                    self.log.info("speech_cancelled: %s", event_id)
                    return
                fallback_used = fallback_used or speech.fallback_used
                error = ";".join(filter(None, [error, speech.error]))
            except Exception as exception:
                code = getattr(exception, "code", type(exception).__name__)
                error = ";".join(filter(None, [error, str(code)]))
                self.store.update_event(
                    event_id,
                    status="error",
                    error=error,
                    fallback_used=fallback_used,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
                self.log.error("speech_failed: %s", code)
                return
        self.store.update_event(
            event_id,
            status="done",
            tts_provider=provider,
            tts_model=model,
            tts_chars=chars,
            fallback_used=fallback_used,
            error=error,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        self.log.info("completion_processed: %s llm=%s tts=%s", completion.source, briefing["provider"], provider or "disabled")

    def stop(self) -> None:
        self.running = False
        self.queue.put(None)
        if self.thread:
            self.thread.join(timeout=2)
        self.speaker.close()

    def status(self) -> dict:
        return {"running": self.running, "queue_size": self.queue.qsize()}
