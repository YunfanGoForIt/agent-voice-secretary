from __future__ import annotations

import fcntl
import json
import logging
import os
import signal
import time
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
        self.reader = SessionReader(config.skill_path)
        self.pipeline = Pipeline(config, self.store)
        self.monitor = Monitor(config, self.reader, self.pipeline.submit)
        self.web = WebService(config, self.store, self.monitor, self.pipeline) if config.web_enabled else None
        self.lock_handle = None
        self.pid_path = config.runtime_dir / "service.pid.json"
        self.ready_path = config.runtime_dir / "ready.json"

    def acquire_lock(self) -> None:
        lock_path = self.config.runtime_dir / "service.lock"
        self.lock_handle = lock_path.open("a+")
        try:
            fcntl.flock(self.lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Agent 秘书台已经在运行") from None

    def write_state(self) -> None:
        self.pid_path.write_text(json.dumps({"pid": os.getpid(), "main": str(PROJECT_ROOT / "main.py")}), encoding="utf-8")
        self.ready_path.write_text(json.dumps({"pid": os.getpid(), "url": self.config.console_url, "time": time.time()}), encoding="utf-8")

    def run(self) -> None:
        self.acquire_lock()
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        stopped = False

        def request_stop(signum: int, frame: object) -> None:
            nonlocal stopped
            stopped = True
            self.monitor.stop()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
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
                fcntl.flock(self.lock_handle.fileno(), fcntl.LOCK_UN)
                self.lock_handle.close()
