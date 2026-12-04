from __future__ import annotations

import json
import logging
import platform
import select
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import Config, PROJECT_ROOT


class MediaController:
    def __init__(self, config: Config):
        self.config = config
        self.active: Dict[int, subprocess.Popen] = {}
        self.lock = threading.Lock()
        self.log = logging.getLogger("secretary.media")

    def pause(self) -> Optional[subprocess.Popen]:
        if not self.config.pause_other_media or platform.system() != "Darwin":
            return None
        command = [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "media_interrupt.py"),
            "--apps",
            ",".join(self.config.macos_media_apps),
            "--max-hold",
            str(self.config.media_pause_max),
        ]
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            assert process.stdout is not None
            ready, _, _ = select.select([process.stdout], [], [], 8)
            if not ready:
                raise TimeoutError("media_ready_timeout")
            result = json.loads(process.stdout.readline())
            if result.get("status") != "ready":
                raise RuntimeError("media_not_ready")
            if not result.get("paused"):
                self.release(process)
                return None
            with self.lock:
                self.active[process.pid] = process
            self.log.info("media_paused: %s", ",".join(result.get("sources") or []))
            return process
        except Exception as error:
            self.log.warning("media_pause_failed: %s", type(error).__name__)
            try:
                self.release(process)
            except Exception:
                pass
            return None

    def resume(self, process: Optional[subprocess.Popen]) -> None:
        if not process:
            return
        with self.lock:
            self.active.pop(process.pid, None)
        self.release(process)

    def release(self, process: subprocess.Popen) -> None:
        try:
            if process.poll() is None and process.stdin:
                process.stdin.write("release\n")
                process.stdin.flush()
                process.stdin.close()
            process.wait(timeout=8)
        except (OSError, BrokenPipeError, subprocess.TimeoutExpired):
            try:
                process.terminate()
                process.wait(timeout=3)
            except Exception:
                pass

    def stop(self) -> None:
        with self.lock:
            processes = list(self.active.values())
            self.active.clear()
        for process in processes:
            self.release(process)

    def playing(self) -> List[str]:
        if platform.system() != "Darwin":
            return []
        try:
            result = subprocess.run(
                [
                    "/usr/bin/osascript", "-l", "JavaScript",
                    str(PROJECT_ROOT / "scripts" / "media-control.jxa"),
                    "playing", *self.config.macos_media_apps,
                ],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if result.returncode != 0:
                return []
            payload = json.loads(result.stdout)
            return list(payload.get("playing") or [])
        except (OSError, ValueError, subprocess.SubprocessError):
            return []
