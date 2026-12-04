from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


class SessionReader:
    def __init__(self, skill_path: Path):
        script = skill_path / "scripts" / "session_reader.py"
        if not script.is_file():
            raise FileNotFoundError(f"agent-session-reader was not found at {script}")
        spec = importlib.util.spec_from_file_location("agent_session_reader_runtime", script)
        if spec is None or spec.loader is None:
            raise ImportError(f"Unable to load {script}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        self.api = module

    def discover(self, source: str) -> List[Any]:
        return self.api.dedupe_sessions(self.api.discover(source))

    def events(self, path: Path) -> Iterator[Dict[str, Any]]:
        return self.api.iter_json_lines(path)

    def source_name(self, source: str) -> str:
        return self.api.SOURCE_NAMES[source]

    def message(self, session: Any, event: Dict[str, Any]) -> Optional[Dict[str, str]]:
        if session.source == "codex" and event.get("type") == "event_msg":
            payload = event.get("payload") or {}
            if payload.get("type") == "agent_message" and isinstance(payload.get("message"), str):
                text = payload["message"].strip()
                if text:
                    return {
                        "role": "assistant",
                        "text": text,
                        "timestamp": str(event.get("timestamp") or ""),
                        "event_id": str(payload.get("id") or ""),
                    }
        message = self.api.event_message(
            event,
            session.source,
            include_injected=False,
            include_tools=False,
            include_thinking=False,
        )
        if not message:
            return None
        message["event_id"] = self.message_id(session.source, event)
        return message

    def message_id(self, source: str, event: Dict[str, Any]) -> str:
        payload = event.get("payload") or {}
        data = event.get("data") or {}
        message = event.get("message") or {}
        if source == "codex":
            return str(payload.get("id") or "")
        if source == "dsh":
            nested = data.get("message") or {}
            return str(nested.get("id") or data.get("id") or "")
        if source == "stepcode":
            return str(event.get("id") or "")
        if source == "antigravity":
            return f"{event.get('type')}:{event.get('step_index')}" if event.get("step_index") is not None else ""
        if source == "workbuddy":
            return str(event.get("id") or "")
        if source == "mcode":
            return str(event.get("message_id") or "")
        if source == "claude":
            return str(message.get("id") or "")
        if source == "kimi":
            return str(message.get("id") or (event.get("event") or {}).get("id") or "")
        return ""
