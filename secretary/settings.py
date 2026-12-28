from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlsplit

from .config import Config, PROJECT_ROOT
from .llm import SYSTEM_PROMPT


SECRET_KEYS = {
    "llm": "LLM_API_KEY",
    "stepfun": "STEPFUN_API_KEY",
    "minimax": "MINIMAX_API_KEY",
    "openai": "OPENAI_API_KEY",
    "mimo": "MIMO_API_KEY",
}
PROVIDER_FIELDS = {
    "stepfun": {
        "api_base": "stepfun_tts_api_base", "model": "stepfun_tts_model",
        "voice": "stepfun_tts_voice", "instruction": "stepfun_tts_instruction",
    },
    "minimax": {
        "api_base": "minimax_tts_api_base", "model": "minimax_tts_model",
        "voice": "minimax_tts_voice", "emotion": "minimax_tts_emotion",
    },
    "openai": {
        "api_base": "openai_tts_api_base", "model": "openai_tts_model",
        "voice": "openai_tts_voice", "instruction": "openai_tts_instruction",
    },
    "mimo": {
        "api_base": "mimo_tts_api_base", "model": "mimo_tts_model",
        "voice": "mimo_tts_voice", "instruction": "mimo_tts_instruction",
    },
}
ENV_FIELD_NAMES = {
    "LLM_API_KEY", "STEPFUN_API_KEY", "MINIMAX_API_KEY", "OPENAI_API_KEY", "MIMO_API_KEY",
    "LLM_API_BASE", "LLM_MODEL", "TTS_PROVIDER", "TTS_FALLBACK_SYSTEM",
    "SYSTEM_VOICE", "STEPFUN_TTS_API_BASE", "STEPFUN_TTS_MODEL", "STEPFUN_TTS_VOICE",
    "STEPFUN_TTS_INSTRUCTION", "MINIMAX_TTS_API_BASE", "MINIMAX_TTS_MODEL",
    "MINIMAX_TTS_VOICE", "MINIMAX_TTS_EMOTION", "OPENAI_TTS_API_BASE",
    "OPENAI_TTS_MODEL", "OPENAI_TTS_VOICE", "OPENAI_TTS_INSTRUCTION",
    "MIMO_TTS_API_BASE", "MIMO_TTS_MODEL", "MIMO_TTS_VOICE", "MIMO_TTS_INSTRUCTION",
    "SECRETARY_NOTIFY_ENABLED", "SECRETARY_SPEECH_ENABLED", "SECRETARY_CONTEXT_TURNS",
    "SECRETARY_SETTLE_SECONDS", "TTS_PAUSE_OTHER_MEDIA", "TTS_MACOS_MEDIA_APPS", "LLM_SYSTEM_PROMPT",
}


class SettingsManager:
    def __init__(self, config: Config, env_path: Path = None, config_path: Path = None):
        self.config = config
        self.env_path = env_path or Path(os.environ.get("SECRETARY_ENV_FILE", str(PROJECT_ROOT / ".env")))
        self.config_path = config_path or Path(os.environ.get("SECRETARY_CONFIG", str(PROJECT_ROOT / "config.json")))
        self.lock = threading.Lock()

    def read(self) -> Dict[str, Any]:
        config = self.config
        providers = {}
        for provider in ("stepfun", "minimax", "openai", "mimo"):
            fields = PROVIDER_FIELDS[provider]
            providers[provider] = {
                public: getattr(config, field_name) for public, field_name in fields.items()
            }
            providers[provider]["configured"] = bool(getattr(config, f"{provider}_api_key"))
        return {
            "llm": {
                "api_base": config.llm_api_base,
                "model": config.llm_model,
                "system_prompt": config.llm_system_prompt or SYSTEM_PROMPT,
                "default_prompt": SYSTEM_PROMPT,
                "configured": bool(config.llm_api_key),
            },
            "tts": {
                "provider": config.tts_provider,
                "fallback_system": config.tts_fallback_system,
                "system_voice": config.system_voice,
                **providers,
            },
            "preferences": {
                "notify_enabled": config.notify_enabled,
                "speech_enabled": config.speech_enabled,
                "context_turns": config.context_turns,
                "settle_seconds": config.settle_seconds,
                "pause_other_media": config.pause_other_media,
                "macos_media_apps": config.macos_media_apps,
            },
            "environment_overrides": sorted(name for name in ENV_FIELD_NAMES if os.environ.get(name)),
        }

    def save(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("设置必须是 JSON 对象")
        if set(payload) - {"llm", "tts", "preferences"}:
            raise ValueError("包含未知的设置分组")
        config_updates: Dict[str, Any] = {}
        secret_updates: Dict[str, str] = {}

        llm = self.section(payload, "llm")
        self.validate_keys(llm, {"api_base", "model", "system_prompt", "api_key", "clear_api_key"}, "llm")
        if "api_base" in llm:
            config_updates["llm_api_base"] = self.url(llm["api_base"])
        if "model" in llm:
            config_updates["llm_model"] = self.text(llm["model"], "model", 200, required=True)
        if "system_prompt" in llm:
            config_updates["llm_system_prompt"] = self.multiline_text(llm["system_prompt"], "system_prompt", 8000)
        self.secret(llm, "llm", secret_updates)

        tts = self.section(payload, "tts")
        self.validate_keys(tts, {"provider", "fallback_system", "system_voice", "stepfun", "minimax", "openai", "mimo"}, "tts")
        if "provider" in tts:
            provider = self.text(tts["provider"], "provider", 30, required=True).lower()
            if provider not in {"system", "stepfun", "minimax", "openai", "mimo"}:
                raise ValueError("不支持的 TTS 提供方")
            config_updates["tts_provider"] = provider
        if "fallback_system" in tts:
            config_updates["tts_fallback_system"] = self.boolean(tts["fallback_system"])
        if "system_voice" in tts:
            config_updates["system_voice"] = self.text(tts["system_voice"], "system_voice", 200)
        for provider in ("stepfun", "minimax", "openai", "mimo"):
            section = tts.get(provider, {})
            if not isinstance(section, dict):
                raise ValueError(f"tts.{provider} 必须是对象")
            allowed = set(PROVIDER_FIELDS[provider]) | {"api_key", "clear_api_key"}
            self.validate_keys(section, allowed, f"tts.{provider}")
            for public, field_name in PROVIDER_FIELDS[provider].items():
                if public not in section:
                    continue
                value = section[public]
                if public == "api_base":
                    value = self.url(value)
                else:
                    value = self.text(value, public, 1000 if public == "instruction" else 300, required=public in {"model", "voice"})
                config_updates[field_name] = value
            self.secret(section, provider, secret_updates)

        preferences = self.section(payload, "preferences")
        self.validate_keys(preferences, {"notify_enabled", "speech_enabled", "context_turns", "settle_seconds", "pause_other_media", "macos_media_apps"}, "preferences")
        for name in ("notify_enabled", "speech_enabled", "pause_other_media"):
            if name in preferences:
                config_updates[name] = self.boolean(preferences[name])
        if "macos_media_apps" in preferences:
            apps = preferences["macos_media_apps"]
            if not isinstance(apps, list) or any(not isinstance(item, str) or len(item) > 200 for item in apps):
                raise ValueError("macos_media_apps 必须是应用标识字符串列表")
            config_updates["macos_media_apps"] = [item.strip() for item in apps if item.strip()]
        if "context_turns" in preferences:
            config_updates["context_turns"] = self.integer(preferences["context_turns"], 1, 10, "context_turns")
        if "settle_seconds" in preferences:
            config_updates["settle_seconds"] = self.number(preferences["settle_seconds"], 1, 60, "settle_seconds")

        with self.lock:
            self.write_config(config_updates)
            self.write_secrets(secret_updates)
        return self.read()

    def section(self, payload: Dict[str, Any], name: str) -> Dict[str, Any]:
        value = payload.get(name, {})
        if not isinstance(value, dict):
            raise ValueError(f"{name} 必须是对象")
        return value

    def validate_keys(self, section: Dict[str, Any], allowed: set, label: str) -> None:
        unknown = set(section) - allowed
        if unknown:
            raise ValueError(f"{label} 包含未知字段：{', '.join(sorted(unknown))}")

    def text(self, value: Any, name: str, limit: int, required: bool = False) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{name} 必须是字符串")
        value = value.strip()
        if required and not value:
            raise ValueError(f"{name} 不能为空")
        if len(value) > limit:
            raise ValueError(f"{name} 最长 {limit} 个字符")
        if "\r" in value or "\n" in value:
            raise ValueError(f"{name} 不能包含换行")
        return value

    def multiline_text(self, value: Any, name: str, limit: int) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{name} 必须是字符串")
        value = value.strip()
        if len(value) > limit:
            raise ValueError(f"{name} 最长 {limit} 个字符")
        if "\x00" in value:
            raise ValueError(f"{name} 包含无效字符")
        return value

    def url(self, value: Any) -> str:
        value = self.text(value, "api_base", 1000, required=True).rstrip("/")
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("接口地址必须是完整的 HTTP 或 HTTPS URL")
        if parsed.username or parsed.password:
            raise ValueError("接口地址不能包含用户名或密码")
        return value

    def boolean(self, value: Any) -> bool:
        if not isinstance(value, bool):
            raise ValueError("开关值必须是布尔类型")
        return value

    def integer(self, value: Any, low: int, high: int, name: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"{name} 必须是 {low} 到 {high} 之间的整数")
        return value

    def number(self, value: Any, low: float, high: float, name: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{name} 必须是 {low} 到 {high} 之间的数字")
        return float(value)

    def secret(self, section: Dict[str, Any], provider: str, updates: Dict[str, str]) -> None:
        key = SECRET_KEYS[provider]
        if section.get("clear_api_key") is True:
            updates[key] = ""
        elif "clear_api_key" in section and not isinstance(section["clear_api_key"], bool):
            raise ValueError("clear_api_key 必须是布尔类型")
        if "api_key" in section:
            value = section["api_key"]
            if not isinstance(value, str) or len(value) > 4096 or "\r" in value or "\n" in value:
                raise ValueError("API Key 格式不正确")
            value = value.strip()
            if value:
                updates[key] = value

    def write_config(self, updates: Dict[str, Any]) -> None:
        if not updates:
            return
        data: Dict[str, Any] = {}
        if self.config_path.is_file():
            loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("config.json 必须是 JSON 对象")
            data = loaded
        data.update(updates)
        self.atomic_write(self.config_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", 0o644)

    def write_secrets(self, updates: Dict[str, str]) -> None:
        if not updates:
            return
        lines: List[str] = []
        if self.env_path.is_file():
            lines = self.env_path.read_text(encoding="utf-8").splitlines()
        remaining = dict(updates)
        output: List[str] = []
        for line in lines:
            stripped = line.strip()
            name = ""
            if stripped and not stripped.startswith("#") and "=" in stripped:
                name = stripped[7:].lstrip() if stripped.startswith("export ") else stripped
                name = name.split("=", 1)[0].strip()
            if name in remaining:
                value = remaining.pop(name)
                if value or name in updates:
                    output.append(f"{name}={self.env_value(value)}")
            else:
                output.append(line)
        for name, value in remaining.items():
            output.append(f"{name}={self.env_value(value)}")
        self.atomic_write(self.env_path, "\n".join(output) + "\n", 0o600)

    def env_value(self, value: str) -> str:
        if not value:
            return ""
        if any(character.isspace() for character in value) or any(character in value for character in "#\"'`\\"):
            return json.dumps(value, ensure_ascii=False)
        return value

    def atomic_write(self, path: Path, content: str, mode: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(content, encoding="utf-8")
            os.chmod(temporary, mode)
            os.replace(temporary, path)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
