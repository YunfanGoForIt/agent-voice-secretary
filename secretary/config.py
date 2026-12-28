from __future__ import annotations

import json
import os
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SOURCES = ["kimi", "dsh", "stepcode", "antigravity", "workbuddy", "mcode", "codex", "claude"]


def parse_dotenv(text: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for raw in text.replace("\ufeff", "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            try:
                value = json.loads(value)
            except ValueError:
                value = value[1:-1]
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].rstrip()
        values[key.strip()] = value
    return values


def as_bool(value: Any, default: bool) -> bool:
    if value is None or value == "":
        return default
    return str(value).strip().lower() not in {"0", "false", "no", "off"}


def as_float(value: Any, default: float, low: float, high: float) -> float:
    try:
        return min(high, max(low, float(value)))
    except (TypeError, ValueError):
        return default


def as_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError):
        return default


def keychain_password(service: str) -> str:
    if platform.system() != "Darwin":
        return ""
    try:
        result = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", service, "-w"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


@dataclass
class Config:
    runtime_dir: Path
    skill_path: Path
    sources: List[str]
    poll_interval: float
    rescan_interval: float
    settle_seconds: float
    context_turns: int
    notify_enabled: bool
    speech_enabled: bool
    web_enabled: bool
    web_host: str
    web_port: int
    llm_api_key: str
    llm_api_base: str
    llm_model: str
    llm_system_prompt: str
    llm_timeout: float
    tts_provider: str
    tts_timeout: float
    tts_fallback_system: bool
    system_voice: str
    pause_other_media: bool
    macos_media_apps: List[str]
    media_pause_max: int
    stepfun_api_key: str
    stepfun_tts_api_base: str
    stepfun_tts_model: str
    stepfun_tts_voice: str
    stepfun_tts_instruction: str
    minimax_api_key: str
    minimax_tts_api_base: str
    minimax_tts_model: str
    minimax_tts_voice: str
    minimax_tts_emotion: str
    openai_api_key: str
    openai_tts_api_base: str
    openai_tts_model: str
    openai_tts_voice: str
    openai_tts_instruction: str
    mimo_api_key: str
    mimo_tts_api_base: str
    mimo_tts_model: str
    mimo_tts_voice: str
    mimo_tts_instruction: str

    @property
    def console_url(self) -> str:
        host = "127.0.0.1" if self.web_host in {"localhost", "::1"} else self.web_host
        return f"http://{host}:{self.web_port}"

    def public_dict(self) -> Dict[str, Any]:
        return {
            "sources": self.sources,
            "poll_interval": self.poll_interval,
            "settle_seconds": self.settle_seconds,
            "context_turns": self.context_turns,
            "notify_enabled": self.notify_enabled,
            "speech_enabled": self.speech_enabled,
            "tts_provider": self.tts_provider,
            "tts_fallback_system": self.tts_fallback_system,
            "pause_other_media": self.pause_other_media,
            "macos_media_apps": self.macos_media_apps,
            "llm_configured": bool(self.llm_api_key),
            "llm_model": self.llm_model,
            "web_url": self.console_url,
        }


def load_config(config_path: Optional[Path] = None) -> Config:
    root = PROJECT_ROOT
    file_values: Dict[str, Any] = {}
    dotenv_values: Dict[str, str] = {}
    env_path = Path(os.environ.get("SECRETARY_ENV_FILE", str(root / ".env"))).expanduser()
    if env_path.is_file():
        dotenv_values = parse_dotenv(env_path.read_text(encoding="utf-8"))
    selected_path = config_path or Path(os.environ.get("SECRETARY_CONFIG", str(root / "config.json")))
    if selected_path.is_file():
        loaded = json.loads(selected_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("config.json must contain a JSON object")
        file_values = loaded

    merged = dict(dotenv_values)
    merged.update(os.environ)

    def get(env_key: str, json_key: str, default: Any = None) -> Any:
        if env_key in merged:
            return merged[env_key]
        return file_values.get(json_key, default)

    sources_value = get("SECRETARY_SOURCES", "sources", SOURCES)
    if isinstance(sources_value, str):
        sources = [item.strip() for item in sources_value.split(",") if item.strip()]
    else:
        sources = list(sources_value)
    unknown = set(sources) - set(SOURCES)
    if unknown:
        raise ValueError(f"Unknown sources: {', '.join(sorted(unknown))}")
    if not sources:
        raise ValueError("At least one source must be enabled")

    provider = str(get("TTS_PROVIDER", "tts_provider", "system")).strip().lower()
    if provider not in {"system", "stepfun", "minimax", "openai", "mimo"}:
        raise ValueError("TTS_PROVIDER must be system, stepfun, minimax, openai, or mimo")
    host = str(get("SECRETARY_HOST", "web_host", "127.0.0.1"))
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The console is local-only; web_host must be a loopback address")

    stepfun_key = str(get("STEPFUN_API_KEY", "stepfun_api_key", "")).strip()
    llm_base = str(get("LLM_API_BASE", "llm_api_base", "https://api.stepfun.com/step_plan/v1")).rstrip("/")
    llm_key = str(get("LLM_API_KEY", "llm_api_key", "")).strip()
    if not llm_key and "stepfun.com" in llm_base:
        llm_key = stepfun_key
    minimax_key = str(get("MINIMAX_API_KEY", "minimax_api_key", "")).strip()
    if not minimax_key and "minimax" in llm_base:
        minimax_key = llm_key
    mimo_key = str(get("MIMO_API_KEY", "mimo_api_key", "")).strip()
    if not mimo_key:
        mimo_key = keychain_password("mimo-api-key")
    runtime_value = str(get("SECRETARY_RUNTIME_DIR", "runtime_dir", str(root / ".runtime")))
    skill_value = str(get(
        "SECRETARY_READER_PATH",
        "skill_path",
        str(Path.home() / ".agents" / "skills" / "agent-session-reader"),
    ))
    media_apps_value = get("TTS_MACOS_MEDIA_APPS", "macos_media_apps", ["com.apple.Music", "com.spotify.client", "com.netease.163music"])
    if isinstance(media_apps_value, str):
        media_apps = [item.strip() for item in media_apps_value.split(",") if item.strip()]
    else:
        media_apps = [str(item).strip() for item in media_apps_value if str(item).strip()]

    return Config(
        runtime_dir=Path(runtime_value).expanduser().resolve(),
        skill_path=Path(skill_value).expanduser().resolve(),
        sources=sources,
        poll_interval=as_float(get("SECRETARY_POLL_INTERVAL", "poll_interval", 1.0), 1.0, 0.2, 30.0),
        rescan_interval=as_float(get("SECRETARY_RESCAN_INTERVAL", "rescan_interval", 10.0), 10.0, 3.0, 120.0),
        settle_seconds=as_float(get("SECRETARY_SETTLE_SECONDS", "settle_seconds", 4.0), 4.0, 1.0, 60.0),
        context_turns=as_int(get("SECRETARY_CONTEXT_TURNS", "context_turns", 6), 6, 1, 10),
        notify_enabled=as_bool(get("SECRETARY_NOTIFY_ENABLED", "notify_enabled", True), True),
        speech_enabled=as_bool(get("SECRETARY_SPEECH_ENABLED", "speech_enabled", True), True),
        web_enabled=as_bool(get("SECRETARY_WEB_ENABLED", "web_enabled", True), True),
        web_host=host,
        web_port=as_int(get("SECRETARY_PORT", "web_port", 8765), 8765, 1024, 65535),
        llm_api_key=llm_key,
        llm_api_base=llm_base,
        llm_model=str(get("LLM_MODEL", "llm_model", "step-3.7-flash")),
        llm_system_prompt=str(get("LLM_SYSTEM_PROMPT", "llm_system_prompt", "")),
        llm_timeout=as_float(get("LLM_TIMEOUT", "llm_timeout", 45.0), 45.0, 5.0, 180.0),
        tts_provider=provider,
        tts_timeout=as_float(get("TTS_TIMEOUT", "tts_timeout", 120.0), 120.0, 5.0, 300.0),
        tts_fallback_system=as_bool(get("TTS_FALLBACK_SYSTEM", "tts_fallback_system", True), True),
        system_voice=str(get("SYSTEM_VOICE", "system_voice", "")),
        pause_other_media=as_bool(get("TTS_PAUSE_OTHER_MEDIA", "pause_other_media", True), True),
        macos_media_apps=media_apps,
        media_pause_max=as_int(get("TTS_MEDIA_PAUSE_MAX", "media_pause_max", 900), 900, 30, 3600),
        stepfun_api_key=stepfun_key,
        stepfun_tts_api_base=str(get("STEPFUN_TTS_API_BASE", "stepfun_tts_api_base", "https://api.stepfun.com")).rstrip("/"),
        stepfun_tts_model=str(get("STEPFUN_TTS_MODEL", "stepfun_tts_model", "stepaudio-2.5-tts")),
        stepfun_tts_voice=str(get("STEPFUN_TTS_VOICE", "stepfun_tts_voice", "yuanqishaonv")),
        stepfun_tts_instruction=str(get("STEPFUN_TTS_INSTRUCTION", "stepfun_tts_instruction", "自然、清晰、可靠，像一位干练的秘书汇报任务结果。")),
        minimax_api_key=minimax_key,
        minimax_tts_api_base=str(get("MINIMAX_TTS_API_BASE", "minimax_tts_api_base", "https://api.minimax.cn/v1")).rstrip("/"),
        minimax_tts_model=str(get("MINIMAX_TTS_MODEL", "minimax_tts_model", "speech-2.8-hd")),
        minimax_tts_voice=str(get("MINIMAX_TTS_VOICE", "minimax_tts_voice", "Chinese (Mandarin)_Gentle_Senior")),
        minimax_tts_emotion=str(get("MINIMAX_TTS_EMOTION", "minimax_tts_emotion", "calm")),
        openai_api_key=str(get("OPENAI_API_KEY", "openai_api_key", "")).strip(),
        openai_tts_api_base=str(get("OPENAI_TTS_API_BASE", "openai_tts_api_base", "https://api.openai.com/v1")).rstrip("/"),
        openai_tts_model=str(get("OPENAI_TTS_MODEL", "openai_tts_model", "gpt-4o-mini-tts")),
        openai_tts_voice=str(get("OPENAI_TTS_VOICE", "openai_tts_voice", "marin")),
        openai_tts_instruction=str(get("OPENAI_TTS_INSTRUCTION", "openai_tts_instruction", "Speak Mandarin Chinese naturally and clearly, like a reliable executive assistant.")),
        mimo_api_key=mimo_key,
        mimo_tts_api_base=str(get("MIMO_TTS_API_BASE", "mimo_tts_api_base", "https://api.xiaomimimo.com/v1")).rstrip("/"),
        mimo_tts_model=str(get("MIMO_TTS_MODEL", "mimo_tts_model", "mimo-v2.5-tts")),
        mimo_tts_voice=str(get("MIMO_TTS_VOICE", "mimo_tts_voice", "mimo_default")),
        mimo_tts_instruction=str(get("MIMO_TTS_INSTRUCTION", "mimo_tts_instruction", "自然、清晰、亲切，像一位干练的中文秘书汇报任务结果。")),
    )
