from __future__ import annotations

import json
import os
import platform
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict
from xml.sax.saxutils import escape

from .config import PROJECT_ROOT, Config

LABEL = "io.github.yunfangoforit.agent-voice-secretary"
WINDOWS_RUN_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS_VALUE = "AgentVoiceSecretary"


def is_windows() -> bool:
    return platform.system() == "Windows"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def windows_launcher_path() -> Path:
    return PROJECT_ROOT / "scripts" / "windows-service.vbs"


def pid_path(config: Config) -> Path:
    return config.runtime_dir / "service.pid.json"


def read_pid(config: Config) -> int:
    try:
        data = json.loads(pid_path(config).read_text(encoding="utf-8"))
        pid = int(data.get("pid") or 0)
        return pid if pid > 0 else 0
    except (OSError, ValueError, TypeError):
        return 0


def process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if is_windows():
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0 and f'"{pid}"' in result.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def owns_process(config: Config, pid: int) -> bool:
    main = str(PROJECT_ROOT / "main.py")
    if is_windows():
        script = f"Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\" | Select-Object -ExpandProperty CommandLine"
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0 and main.lower() in result.stdout.lower()
    result = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, check=False)
    return result.returncode == 0 and main in result.stdout


def wait_ready(config: Config, timeout: float = 20.0, expected_pid: int = 0) -> int:
    deadline = time.monotonic() + timeout
    ready = config.runtime_dir / "ready.json"
    while time.monotonic() < deadline:
        try:
            data = json.loads(ready.read_text(encoding="utf-8"))
            pid = int(data["pid"])
            if (not expected_pid or pid == expected_pid) and process_alive(pid):
                return pid
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(0.2)
    raise RuntimeError("服务启动超时，请查看 .runtime/service-error.log")


def terminate_process(pid: int, force: bool = False) -> None:
    if is_windows():
        if not force:
            try:
                os.kill(pid, signal.CTRL_BREAK_EVENT)
                return
            except (OSError, AttributeError):
                pass
        command = ["taskkill", "/PID", str(pid), "/T"]
        if force:
            command.append("/F")
        subprocess.run(command, capture_output=True, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)


def stop_standalone(config: Config) -> int:
    pid = read_pid(config)
    if not pid:
        return 0
    if not process_alive(pid):
        try:
            pid_path(config).unlink()
        except OSError:
            pass
        return 0
    if not owns_process(config, pid):
        raise RuntimeError(f"PID {pid} 不属于当前秘书台，未停止该进程")
    terminate_process(pid)
    deadline = time.monotonic() + 5
    while process_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if process_alive(pid):
        terminate_process(pid, force=True)
        deadline = time.monotonic() + 2
        while process_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
    if process_alive(pid):
        raise RuntimeError(f"PID {pid} 未及时退出，请检查运行日志")
    return pid


def start_background(config: Config) -> int:
    existing = read_pid(config)
    if existing and process_alive(existing) and owns_process(config, existing):
        return existing
    config.runtime_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = config.runtime_dir / "service.log"
    stderr_path = config.runtime_dir / "service-error.log"
    env = os.environ.copy()
    env["SECRETARY_SERVICE_MODE"] = "background"
    options = {
        "cwd": str(PROJECT_ROOT),
        "stdin": subprocess.DEVNULL,
        "env": env,
    }
    if is_windows():
        options["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 512)
    else:
        options["start_new_session"] = True
    with stdout_path.open("a") as stdout, stderr_path.open("a") as stderr:
        process = subprocess.Popen(
            [os.environ.get("SECRETARY_PYTHON", sys.executable), str(PROJECT_ROOT / "main.py"), "run"],
            stdout=stdout,
            stderr=stderr,
            **options,
        )
    try:
        return wait_ready(config, expected_pid=process.pid)
    except Exception:
        if process_alive(process.pid) and owns_process(config, process.pid):
            terminate_process(process.pid, force=True)
        raise


def launch_target() -> str:
    return f"gui/{os.getuid()}"


def launchctl(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise RuntimeError(f"launchctl 失败：{result.stderr.strip()[:200]}")
    return result


def build_plist(config: Config) -> str:
    values = {
        "label": LABEL,
        "python": sys.executable,
        "main": str(PROJECT_ROOT / "main.py"),
        "root": str(PROJECT_ROOT),
        "stdout": str(config.runtime_dir / "service.log"),
        "stderr": str(config.runtime_dir / "service-error.log"),
    }
    values = {key: escape(value) for key, value in values.items()}
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{values['label']}</string>
  <key>ProgramArguments</key>
  <array><string>{values['python']}</string><string>{values['main']}</string><string>run</string></array>
  <key>WorkingDirectory</key><string>{values['root']}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>{values['stdout']}</string>
  <key>StandardErrorPath</key><string>{values['stderr']}</string>
</dict>
</plist>
"""


def windows_registry_command() -> str:
    return f'wscript.exe "{windows_launcher_path()}" "{sys.executable}"'


def install(config: Config) -> int:
    config.runtime_dir.mkdir(parents=True, exist_ok=True)
    if is_windows():
        stop_standalone(config)
        subprocess.run(
            ["reg.exe", "add", WINDOWS_RUN_KEY, "/v", WINDOWS_VALUE, "/t", "REG_SZ", "/d", windows_registry_command(), "/f"],
            capture_output=True,
            text=True,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return start_background(config)
    destination = plist_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    launchctl("bootout", launch_target(), str(destination), check=False)
    stop_standalone(config)
    destination.write_text(build_plist(config), encoding="utf-8")
    launchctl("bootstrap", launch_target(), str(destination))
    launchctl("kickstart", "-k", f"{launch_target()}/{LABEL}")
    return wait_ready(config)


def stop(config: Config) -> int:
    if is_windows():
        return stop_standalone(config)
    destination = plist_path()
    if destination.exists():
        launchctl("bootout", launch_target(), str(destination), check=False)
    return stop_standalone(config)


def uninstall(config: Config) -> int:
    pid = stop(config)
    if is_windows():
        subprocess.run(
            ["reg.exe", "delete", WINDOWS_RUN_KEY, "/v", WINDOWS_VALUE, "/f"],
            capture_output=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    else:
        try:
            plist_path().unlink()
        except FileNotFoundError:
            pass
    return pid


def windows_autostart_installed() -> bool:
    result = subprocess.run(
        ["reg.exe", "query", WINDOWS_RUN_KEY, "/v", WINDOWS_VALUE],
        capture_output=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.returncode == 0


def status(config: Config) -> Dict[str, object]:
    pid = read_pid(config)
    alive = process_alive(pid) if pid else False
    return {
        "running": alive,
        "pid": pid if alive else 0,
        "autostart_installed": windows_autostart_installed() if is_windows() else plist_path().is_file(),
        "console": config.console_url,
        "platform": platform.system(),
    }
