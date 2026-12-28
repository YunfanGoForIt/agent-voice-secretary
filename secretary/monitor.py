from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import Config
from .reader import SessionReader
from .text import shorten


@dataclass
class Completion:
    source: str
    source_name: str
    session_id: str
    session_path: str
    workspace: str
    title: str
    summary: str
    context: List[Dict[str, str]]


@dataclass
class Tracker:
    session: Any
    offset: int = 0
    size: int = 0
    mtime_ns: int = 0
    pending: bytes = b""
    event_count: int = 0
    messages: List[Dict[str, str]] = field(default_factory=list)
    candidate: Optional[Dict[str, str]] = None
    turn_answer: Optional[Dict[str, str]] = None
    delegated: bool = False
    last_activity: float = 0.0
    seen: List[str] = field(default_factory=list)
    history_loaded: bool = False
    compressed_ready: bool = False
    compressed_pending: bool = False
    emit_first_compressed: bool = False
    baseline_mtime: float = 0.0
    last_change_at: float = 0.0
    last_read_at: float = 0.0


class Monitor:
    def __init__(self, config: Config, reader: SessionReader, on_completion: Callable[[Completion], None]):
        self.config = config
        self.reader = reader
        self.on_completion = on_completion
        self.trackers: Dict[str, Tracker] = {}
        self.started_at = time.time()
        self.last_scan = 0.0
        self.last_completion = 0.0
        self.running = False
        self.stop_event = threading.Event()
        self.compressed_debounce = max(1.5, config.poll_interval)
        self.compressed_min_interval = max(3.0, config.poll_interval * 3)
        self.max_messages = max(16, config.context_turns * 4)
        self.log = logging.getLogger("secretary.monitor")

    def start(self) -> None:
        self.running = True
        self.stop_event.clear()
        self.scan(initial=True)
        self.log.info("monitor_started", extra={"tracked": len(self.trackers)})

    def run(self) -> None:
        self.start()
        next_scan = time.monotonic() + self.config.rescan_interval
        while self.running:
            self.poll()
            if time.monotonic() >= next_scan:
                self.scan(initial=False)
                next_scan = time.monotonic() + self.config.rescan_interval
            self.dispatch_due()
            self.stop_event.wait(self.config.poll_interval)

    def stop(self) -> None:
        self.running = False
        self.stop_event.set()

    def scan(self, initial: bool = False) -> None:
        for source in self.config.sources:
            try:
                sessions = self.reader.discover(source)
            except Exception as error:
                self.log.warning("discovery_failed: %s %s", source, type(error).__name__)
                continue
            for session in sessions:
                key = str(session.path)
                if key in self.trackers or session.path.suffix == ".db":
                    continue
                tracker = Tracker(session=session)
                self.trackers[key] = tracker
                emit = not initial and self.is_new_file(session.path)
                self.initialize(tracker, emit=emit)
        self.last_scan = time.time()

    def is_new_file(self, path: Path) -> bool:
        try:
            stat = path.stat()
            created = getattr(stat, "st_birthtime", stat.st_ctime)
            return created >= self.started_at - max(2.0, self.config.poll_interval * 2)
        except OSError:
            return False

    def initialize(self, tracker: Tracker, emit: bool) -> None:
        try:
            stat = tracker.session.path.stat()
            tracker.size = stat.st_size
            tracker.mtime_ns = stat.st_mtime_ns
            tracker.baseline_mtime = stat.st_mtime
            tracker.last_activity = time.monotonic()
            if self.is_compressed(tracker.session.path):
                tracker.emit_first_compressed = emit
                tracker.compressed_pending = emit
                tracker.last_change_at = time.monotonic() if emit else 0.0
                return
            tracker.history_loaded = emit
            tracker.offset = 0 if emit else stat.st_size
            if emit:
                tracker.size = 0
                tracker.mtime_ns = 0
        except OSError:
            return

    def poll(self) -> None:
        for tracker in list(self.trackers.values()):
            try:
                self.read_new(tracker)
            except FileNotFoundError:
                continue
            except Exception as error:
                self.log.warning("poll_failed: %s %s", tracker.session.source, type(error).__name__)

    def is_compressed(self, path: Path) -> bool:
        return path.name.endswith((".zst", ".zstd"))

    def read_new(self, tracker: Tracker) -> None:
        if tracker.delegated:
            return
        path = tracker.session.path
        stat = path.stat()
        now = time.monotonic()
        changed = stat.st_size != tracker.size or stat.st_mtime_ns != tracker.mtime_ns
        if self.is_compressed(path):
            if changed:
                tracker.size = stat.st_size
                tracker.mtime_ns = stat.st_mtime_ns
                tracker.compressed_pending = True
                tracker.last_change_at = now
            if not tracker.compressed_pending:
                return
            if now - tracker.last_change_at < self.compressed_debounce:
                return
            if now - tracker.last_read_at < self.compressed_min_interval:
                return
            tracker.compressed_pending = False
            tracker.last_read_at = now
            self.read_compressed(tracker)
            return

        if not changed:
            return
        tracker.size = stat.st_size
        tracker.mtime_ns = stat.st_mtime_ns
        if stat.st_size < tracker.offset:
            tracker.offset = 0
            tracker.pending = b""
            tracker.messages.clear()
            tracker.history_loaded = True
            with path.open("rb") as handle:
                data = handle.read()
            tracker.offset = stat.st_size
            self.process_bytes(tracker, data, emit=False, include_tail=True)
            return
        if not tracker.history_loaded:
            self.load_plain_history(tracker)
        with path.open("rb") as handle:
            handle.seek(tracker.offset)
            chunk = handle.read(stat.st_size - tracker.offset)
        tracker.offset += len(chunk)
        data = tracker.pending + chunk
        lines = data.split(b"\n")
        tracker.pending = lines.pop()
        changed_events = False
        for raw in lines:
            if self.process_json_line(tracker, raw, emit=True):
                changed_events = True
        if changed_events:
            tracker.last_activity = now

    def load_plain_history(self, tracker: Tracker) -> None:
        with tracker.session.path.open("rb") as handle:
            data = handle.read(tracker.offset)
        tracker.history_loaded = True
        self.process_bytes(tracker, data, emit=False, include_tail=True)

    def process_bytes(self, tracker: Tracker, data: bytes, emit: bool, include_tail: bool) -> None:
        lines = data.split(b"\n")
        tail = lines.pop()
        for raw in lines:
            self.process_json_line(tracker, raw, emit=emit)
        if include_tail and tail:
            if not self.process_json_line(tracker, tail, emit=emit):
                tracker.pending = tail

    def process_json_line(self, tracker: Tracker, raw: bytes, emit: bool) -> bool:
        if not raw.strip():
            return False
        try:
            event = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            return False
        if not isinstance(event, dict):
            return False
        self.process_event(tracker, event, emit=emit)
        return True

    def read_compressed(self, tracker: Tracker) -> None:
        events = list(self.reader.events(tracker.session.path))
        if not tracker.compressed_ready:
            tracker.messages.clear()
            for event in events:
                self.process_event(tracker, event, emit=False)
            tracker.compressed_ready = True
            tracker.event_count = len(events)
            if tracker.delegated:
                tracker.candidate = None
                tracker.turn_answer = None
                return
            terminal = self.last_terminal_event(tracker.session.source, events)
            if terminal and not self.is_codex_fork(events):
                allow = tracker.emit_first_compressed or self.is_recent_terminal(tracker, terminal)
                if allow:
                    self.process_event(tracker, terminal, emit=True)
                    tracker.last_activity = time.monotonic()
            tracker.emit_first_compressed = False
            return
        if len(events) < tracker.event_count:
            tracker.messages.clear()
            tracker.event_count = len(events)
            for event in events:
                self.process_event(tracker, event, emit=False)
            return
        new_events = events[tracker.event_count:]
        tracker.event_count = len(events)
        for event in new_events:
            self.process_event(tracker, event, emit=True)
        if new_events:
            tracker.last_activity = time.monotonic()

    def is_codex_fork(self, events: List[Dict[str, Any]]) -> bool:
        if not events:
            return False
        first = events[0]
        return first.get("type") == "session_meta" and bool((first.get("payload") or {}).get("forked_from_id"))

    def last_terminal_event(self, source: str, events: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        for event in reversed(events):
            kind = event.get("type")
            if source == "dsh" and kind == "turn/end":
                data = event.get("data") or {}
                reason = data.get("reason")
                completed = reason.get("kind") if isinstance(reason, dict) else (reason or data.get("kind"))
                if completed == "completed":
                    return event
            if source == "codex":
                payload = event.get("payload") or {}
                if kind == "event_msg" and payload.get("type") == "task_complete":
                    return event
                if kind == "response_item" and payload.get("type") == "message" and payload.get("phase") == "final_answer":
                    return event
        return None

    def is_recent_terminal(self, tracker: Tracker, event: Dict[str, Any]) -> bool:
        timestamp = self.event_timestamp(event)
        if timestamp is None:
            return False
        cutoff = max(self.started_at, tracker.baseline_mtime) - 5.0
        return timestamp >= cutoff

    def event_timestamp(self, event: Dict[str, Any]) -> Optional[float]:
        value = event.get("timestamp")
        if value is None:
            value = event.get("time")
        if isinstance(value, (int, float)):
            number = float(value)
            return number / 1000.0 if number > 10_000_000_000 else number
        if isinstance(value, str) and value:
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return None
        return None

    def upsert_message(self, tracker: Tracker, message: Dict[str, str]) -> Dict[str, str]:
        event_id = message.get("event_id", "")
        if event_id:
            for existing in reversed(tracker.messages):
                if existing.get("event_id") == event_id and existing.get("role") == message["role"]:
                    old = existing["text"]
                    new = message["text"]
                    if new == old or new in old:
                        return existing
                    if old in new:
                        existing.update(message)
                    else:
                        existing["text"] = f"{old}\n\n{new}"
                        existing["timestamp"] = message.get("timestamp", "")
                    return existing
        if tracker.messages:
            last = tracker.messages[-1]
            if last["role"] == message["role"] and last["text"] == message["text"]:
                return last
        tracker.messages.append(dict(message))
        if len(tracker.messages) > self.max_messages:
            del tracker.messages[:-self.max_messages]
        return tracker.messages[-1]

    def process_event(self, tracker: Tracker, event: Dict[str, Any], emit: bool) -> None:
        source = tracker.session.source
        kind = str(event.get("type") or "")
        if source == "dsh" and kind == "session":
            try:
                depth = int(event.get("delegationDepth") or 0)
            except (TypeError, ValueError):
                depth = 0
            tracker.delegated = bool(event.get("parentSession")) or depth > 0
        if tracker.delegated:
            tracker.candidate = None
            tracker.turn_answer = None
            return

        nested = event.get("event") or {} if source == "kimi" else {}
        nested_kind = str(nested.get("type") or "") if isinstance(nested, dict) else ""
        if (source == "kimi" and kind == "turn.prompt") or (source == "dsh" and kind == "turn/start"):
            tracker.turn_answer = None
        if source == "kimi" and kind in {"task.terminated", "prompt.steered"}:
            tracker.turn_answer = None
        if source == "antigravity" and kind == "GENERIC" and event.get("status") == "RUNNING":
            tracker.turn_answer = None
            tracker.candidate = None

        tool_activity = (
            (source == "kimi" and nested_kind == "tool.call")
            or (source == "dsh" and kind == "tool/call")
            or (source == "antigravity" and bool(event.get("tool_calls")))
            or (source == "workbuddy" and kind == "function_call")
            or (source == "codex" and kind == "response_item" and str((event.get("payload") or {}).get("type") or "").endswith("function_call"))
        )
        if tool_activity:
            tracker.turn_answer = None
            if source == "antigravity":
                tracker.candidate = None

        message = self.reader.message(tracker.session, event)
        stored = self.upsert_message(tracker, message) if message else None
        if stored and stored["role"] == "user":
            tracker.turn_answer = None
        elif stored and stored["role"] == "assistant":
            if source == "kimi" and kind == "context.append_loop_event" and nested_kind == "content.part":
                tracker.turn_answer = stored
            elif source == "dsh" and kind == "assistant/message":
                tracker.turn_answer = stored
            elif source == "antigravity" and kind == "PLANNER_RESPONSE" and event.get("status") == "DONE" and not event.get("tool_calls"):
                tracker.turn_answer = stored

        if not emit:
            return
        candidate: Optional[Dict[str, str]] = None

        if source == "codex":
            payload = event.get("payload") or {}
            if stored and ((kind == "response_item" and payload.get("phase") == "final_answer") or (kind == "event_msg" and payload.get("phase") == "final_answer")):
                candidate = stored
            elif kind == "event_msg" and payload.get("type") == "task_complete":
                candidate = self.latest_answer(tracker)
        elif source == "kimi":
            if kind == "turn.ended" and event.get("reason") == "completed":
                candidate = tracker.turn_answer
            elif kind == "prompt.completed" and event.get("reason") == "completed":
                candidate = tracker.turn_answer
        elif source == "dsh" and kind == "turn/end":
            data = event.get("data") or {}
            reason = data.get("reason")
            completed = reason.get("kind") if isinstance(reason, dict) else (reason or data.get("kind"))
            if completed == "completed":
                candidate = tracker.turn_answer
        elif source == "stepcode" and stored and stored["role"] == "assistant":
            stop = str((event.get("message") or {}).get("stopReason") or "").lower()
            if stop in {"stop", "end_turn", "complete", "completed"}:
                candidate = stored
        elif source == "workbuddy" and stored and stored["role"] == "assistant" and event.get("status") == "completed":
            candidate = stored
        elif source == "mcode" and stored and stored["role"] == "assistant":
            stop = str((event.get("message") or {}).get("stopReason") or "").lower()
            if stop in {"stop", "end_turn", "complete", "completed"}:
                candidate = stored
        elif source == "claude" and stored and stored["role"] == "assistant":
            if (event.get("message") or {}).get("stop_reason") == "end_turn":
                candidate = stored
        elif source == "antigravity":
            if stored and stored["role"] == "assistant" and kind == "PLANNER_RESPONSE" and event.get("status") == "DONE" and not event.get("tool_calls"):
                candidate = tracker.turn_answer

        if candidate and candidate.get("text", "").strip():
            tracker.candidate = dict(candidate)

    def latest_answer(self, tracker: Tracker) -> Optional[Dict[str, str]]:
        last_user = -1
        last_assistant = -1
        for index, message in enumerate(tracker.messages):
            if message["role"] == "user":
                last_user = index
            elif message["role"] == "assistant":
                last_assistant = index
        if last_assistant < 0 or last_assistant < last_user:
            return None
        return tracker.messages[last_assistant]

    def dispatch_due(self) -> None:
        now = time.monotonic()
        for tracker in list(self.trackers.values()):
            candidate = tracker.candidate
            if not candidate or now - tracker.last_activity < self.config.settle_seconds:
                continue
            tracker.candidate = None
            fingerprint = hashlib.sha256(candidate["text"].encode("utf-8")).hexdigest()
            if fingerprint in tracker.seen:
                continue
            tracker.seen.append(fingerprint)
            if len(tracker.seen) > 100:
                del tracker.seen[:-100]
            context = recent_turns(tracker.messages, self.config.context_turns)
            if not context:
                continue
            session = tracker.session
            title = session.title or shorten(context[-1]["user"], 42) or "Agent 任务"
            completion = Completion(
                source=session.source,
                source_name=self.reader.source_name(session.source),
                session_id=session.session_id,
                session_path=str(session.path),
                workspace=session.workspace or "",
                title=title,
                summary=candidate["text"],
                context=context,
            )
            self.last_completion = time.time()
            try:
                self.on_completion(completion)
            except Exception as error:
                self.log.error("completion_dispatch_failed: %s", type(error).__name__)

    def status(self) -> Dict[str, Any]:
        by_source: Dict[str, int] = {source: 0 for source in self.config.sources}
        for tracker in self.trackers.values():
            by_source[tracker.session.source] = by_source.get(tracker.session.source, 0) + 1
        return {
            "running": self.running,
            "started_at": datetime.fromtimestamp(self.started_at).astimezone().isoformat(timespec="seconds"),
            "tracked_files": len(self.trackers),
            "delegated_files": sum(1 for tracker in self.trackers.values() if tracker.delegated),
            "pending_candidates": sum(1 for tracker in self.trackers.values() if tracker.candidate),
            "by_source": by_source,
            "last_scan": datetime.fromtimestamp(self.last_scan).astimezone().isoformat(timespec="seconds") if self.last_scan else "",
            "last_completion": datetime.fromtimestamp(self.last_completion).astimezone().isoformat(timespec="seconds") if self.last_completion else "",
        }


def recent_turns(messages: List[Dict[str, str]], max_turns: int) -> List[Dict[str, str]]:
    turns: List[Dict[str, str]] = []
    user: Optional[Dict[str, str]] = None
    assistant: Optional[Dict[str, str]] = None
    for message in messages:
        if message["role"] == "user":
            if user is not None and assistant is not None:
                turns.append({
                    "user": user["text"], "assistant": assistant["text"],
                    "timestamp": assistant.get("timestamp", ""),
                })
            user = message
            assistant = None
        elif message["role"] == "assistant" and user is not None:
            assistant = message
    if user is not None and assistant is not None:
        turns.append({
            "user": user["text"], "assistant": assistant["text"],
            "timestamp": assistant.get("timestamp", ""),
        })
    return turns[-max_turns:]
