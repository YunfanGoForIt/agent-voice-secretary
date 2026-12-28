from __future__ import annotations

import json
import logging
import os
import signal
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl
from pathlib import Path
from typing import Optional

from .config import Config, PROJECT_ROOT
from .monitor import Monitor
from .pipeline import Pipeline
from .reader import SessionReader
from .store import Store
from .web import WebService


class Application:
    def __init__(self, config: Config):
        self.config = config
        self.config.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.store = Store(config.runtime_dir / "history.db")
        interrupted = self.store.recover_interrupted()
        if interrupted:
            logging.getLogger("secretary").info("recovered_interrupted_events: %s", interrupted)
        self.reader = SessionReader(config.skill_path)
        self.pipeline = Pipeline(config, self.store)
        self.monitor = Monitor(config, self.reader, self.pipeline.submit)
        self.web = WebService(config, self.store, self.monitor, self.pipeline) if config.web_enabled else None
        self.lock_handle = None
        self.pid_path = config.runtime_dir / "service.pid.json"
        self.ready_path = config.runtime_dir / "ready.json"

    def acquire_lock(self) -> None:
        lock_path = self.config.runtime_dir / "service.lock"
        self.lock_handle = lock_path.open("a+b")
        try:
            if os.name == "nt":
                self.lock_handle.seek(0, os.SEEK_END)
                if self.lock_handle.tell() == 0:
                    self.lock_handle.write(b"\0")
                    self.lock_handle.flush()
                self.lock_handle.seek(0)
                msvcrt.locking(self.lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(self.lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            self.lock_handle.close()
            raise RuntimeError("Agent 秘书台已经在运行") from None

    def write_state(self) -> None:
        self.pid_path.write_text(json.dumps({"pid": os.getpid(), "main": str(PROJECT_ROOT / "main.py")}), encoding="utf-8")
        self.ready_path.write_text(json.dumps({"pid": os.getpid(), "url": self.config.console_url, "time": time.time()}), encoding="utf-8")

    def run(self) -> None:
        self.acquire_lock()
        log_options = {"level": logging.INFO, "format": "%(asctime)s %(levelname)s %(name)s %(message)s"}
        if os.name == "nt" and os.environ.get("SECRETARY_SERVICE_MODE") == "background":
            log_options["filename"] = str(self.config.runtime_dir / "service.log")
        logging.basicConfig(**log_options)
        stopped = False

        def request_stop(signum: int, frame: object) -> None:
            nonlocal stopped
            stopped = True
            self.monitor.stop()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, request_stop)
        try:
            self.pipeline.start()
            if self.web:
                self.web.start()
            self.write_state()
            logging.getLogger("secretary").info("console: %s", self.config.console_url)
            self.monitor.run()
        finally:
            self.monitor.stop()
            if self.web:
                self.web.stop()
            self.pipeline.stop()
            for path in (self.ready_path, self.pid_path):
                try:
                    path.unlink()
                except OSError:
                    pass
            if self.lock_handle:
                if os.name == "nt":
                    self.lock_handle.seek(0)
                    msvcrt.locking(self.lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(self.lock_handle.fileno(), fcntl.LOCK_UN)
                self.lock_handle.close()
