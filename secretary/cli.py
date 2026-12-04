from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Optional, Sequence

from .app import Application
from .config import PROJECT_ROOT, SOURCES, load_config
from .llm import SecretaryWriter
from .monitor import Completion, Monitor, Tracker
from .notify import Notifier
from .reader import SessionReader
from .service import install, start_background, status, stop, uninstall
from .tts import Speaker


def doctor() -> int:
    config = load_config()
    print("Agent 秘书台诊断\n")
    system = platform.system()
    checks = {
        "Python": f"{platform.python_version()}",
        "Operating System": system,
        "Session Reader": config.skill_path.is_dir(),
        "zstd": bool(shutil.which("zstd")),
        "LLM 已配置": bool(config.llm_api_key),
        "TTS": config.tts_provider,
    }
    if system == "Darwin":
        checks.update({
            "osascript": Path("/usr/bin/osascript").is_file(),
            "say": Path("/usr/bin/say").is_file(),
            "afplay": Path("/usr/bin/afplay").is_file(),
        })
    elif system == "Windows":
        checks.update({
            "powershell": bool(shutil.which("powershell.exe")),
            "wscript": bool(shutil.which("wscript.exe")),
            "reg": bool(shutil.which("reg.exe")),
        })
    for name, value in checks.items():
        print(f"  {name:<18} {value}")
    print("\n逐 Agent 检查真实会话：")
    reader = SessionReader(config.skill_path)
    failures = 0
    for source in SOURCES:
        try:
            sessions = sorted(reader.discover(source), key=lambda item: item.mtime, reverse=True)
            readable = next((item for item in sessions if item.path.suffix != ".db"), None)
            if not readable:
                print(f"  {source:<12} 无可用文本会话")
                failures += 1
                continue
            monitor = Monitor(config, reader, lambda completion: None)
            tracker = Tracker(session=readable)
            count = 0
            for event in reader.events(readable.path):
                if reader.message(readable, event):
                    count += 1
                monitor.process_event(tracker, event, emit=True)
            candidate = bool(tracker.candidate)
            print(f"  {source:<12} OK  消息 {count:<5} 文件 {readable.path.name}  末尾完成信号 {candidate}")
        except Exception as error:
            failures += 1
            print(f"  {source:<12} 失败  {type(error).__name__}")
    print("\n注意：末尾完成信号仅表示最近一条助手消息是否符合结束形状，不会触发通知。")
    return 1 if failures else 0


def make_demo_completion(text: str) -> Completion:
    return Completion(
        source="manual",
        source_name="手动测试",
        session_id="manual",
        session_path="",
        workspace="",
        title="秘书模型测试",
        summary=text,
        context=[{"user": "请汇报这次任务", "assistant": text, "timestamp": ""}],
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="监听本地 Agent 完成消息，通知并用秘书口吻朗读。")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="在前台运行服务")
    sub.add_parser("start", help="在后台启动")
    sub.add_parser("stop", help="停止服务，保留自启动配置")
    sub.add_parser("restart", help="重启后台服务")
    sub.add_parser("install", help="安装并启动 macOS 登录自启动")
    sub.add_parser("uninstall", help="停止并移除登录自启动")
    sub.add_parser("status", help="查看服务状态")
    sub.add_parser("doctor", help="逐一检查 Agent、依赖与模型配置")
    sub.add_parser("console", help="打开本地控制台")
    speak_parser = sub.add_parser("speak", help="测试当前 TTS")
    speak_parser.add_argument("text", nargs="?", default="秘书台语音测试成功。")
    notify_parser = sub.add_parser("notify", help="测试 macOS 通知")
    notify_parser.add_argument("text", nargs="?", default="秘书台通知测试成功。")
    summary_parser = sub.add_parser("summarize", help="测试一次秘书模型改写")
    summary_parser.add_argument("text")
    args = parser.parse_args(argv)
    command = args.command or "run"

    try:
        config = load_config()
        if command == "doctor":
            return doctor()
        if command == "run":
            Application(config).run()
            return 0
        if command == "start":
            pid = start_background(config)
            print(f"秘书台已运行，PID {pid}。控制台：{config.console_url}")
            return 0
        if command == "stop":
            pid = stop(config)
            print(f"服务已停止，PID {pid}。" if pid else "服务未运行。")
            return 0
        if command == "restart":
            stop(config)
            pid = start_background(config)
            print(f"秘书台已重启，PID {pid}。控制台：{config.console_url}")
            return 0
        if command == "install":
            pid = install(config)
            print(f"登录自启动已安装，PID {pid}。控制台：{config.console_url}")
            return 0
        if command == "uninstall":
            pid = uninstall(config)
            print(f"登录自启动已移除。" + (f" 已停止 PID {pid}。" if pid else ""))
            return 0
        if command == "status":
            print(json.dumps(status(config), ensure_ascii=False, indent=2))
            return 0
        if command == "console":
            webbrowser.open(config.console_url)
            return 0
        if command == "speak":
            result = Speaker(config).speak(args.text)
            print(json.dumps(result.__dict__, ensure_ascii=False))
            return 0
        if command == "notify":
            sent, error = Notifier(config.notify_enabled).send("Agent 秘书台", args.text, "通知测试")
            print(json.dumps({"sent": sent, "error": error}, ensure_ascii=False))
            return 0 if sent else 1
        if command == "summarize":
            result = SecretaryWriter(config).write(make_demo_completion(args.text))
            print(result["text"])
            print(json.dumps({key: value for key, value in result.items() if key != "text"}, ensure_ascii=False), file=sys.stderr)
            return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
