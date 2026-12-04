from __future__ import annotations

import platform
import subprocess
from typing import Tuple

from .text import shorten


def apple_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")


class Notifier:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled

    def send(self, title: str, message: str, subtitle: str = "") -> Tuple[bool, str]:
        if not self.enabled:
            return False, "notification_disabled"
        if platform.system() != "Darwin":
            return False, "notification_requires_macos"
        script = (
            f'display notification "{apple_string(shorten(message, 220))}" '
            f'with title "{apple_string(title)}" subtitle "{apple_string(shorten(subtitle, 80))}"'
        )
        try:
            result = subprocess.run(
                ["/usr/bin/osascript", "-e", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )
            return (result.returncode == 0, "" if result.returncode == 0 else "notification_failed")
        except (OSError, subprocess.TimeoutExpired):
            return False, "notification_failed"
