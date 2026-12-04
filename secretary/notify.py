from __future__ import annotations

import os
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
        system = platform.system()
        if system == "Darwin":
            return self.send_macos(title, message, subtitle)
        if system == "Windows":
            return self.send_windows(title, message, subtitle)
        return False, "notification_unsupported_platform"

    def send_macos(self, title: str, message: str, subtitle: str) -> Tuple[bool, str]:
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

    def send_windows(self, title: str, message: str, subtitle: str) -> Tuple[bool, str]:
        env = os.environ.copy()
        env["SECRETARY_NOTIFICATION_TITLE"] = f"{title} · {subtitle}" if subtitle else title
        env["SECRETARY_NOTIFICATION_TEXT"] = shorten(message, 220)
        script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Icon = [System.Drawing.SystemIcons]::Information
$icon.Text = 'Agent Voice Secretary'
$icon.Visible = $true
$icon.ShowBalloonTip(6000, $env:SECRETARY_NOTIFICATION_TITLE, $env:SECRETARY_NOTIFICATION_TEXT, [System.Windows.Forms.ToolTipIcon]::Info)
Start-Sleep -Seconds 7
$icon.Dispose()
"""
        try:
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return True, ""
        except OSError:
            return False, "notification_failed"
