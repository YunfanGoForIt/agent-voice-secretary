from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from .config import Config
from .monitor import Monitor
from .pipeline import Pipeline
from .store import Store


class WebService:
    def __init__(self, config: Config, store: Store, monitor: Monitor, pipeline: Pipeline):
        self.config = config
        self.store = store
        self.monitor = monitor
        self.pipeline = pipeline
        self.server: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        service = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "AgentSecretary/0.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def allowed(self) -> bool:
                if self.headers.get("X-Secretary-Client") != "1":
                    return False
                expected = {f"127.0.0.1:{service.config.web_port}", f"localhost:{service.config.web_port}"}
                return self.headers.get("Host", "") in expected

            def send_json(self, payload: Dict[str, Any], status: int = 200) -> None:
                content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(content)

            def send_asset(self, name: str) -> None:
                files = {
                    "/": ("index.html", "text/html; charset=utf-8"),
                    "/index.html": ("index.html", "text/html; charset=utf-8"),
                    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
                }
                selected = files.get(name)
                if not selected:
                    self.send_json({"error": "not_found"}, 404)
                    return
                filename, content_type = selected
                content = (Path(__file__).resolve().parent.parent / "web" / filename).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(content)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path in {"/", "/index.html", "/app.js", "/styles.css"}:
                    self.send_asset(parsed.path)
                    return
                if not self.allowed():
                    self.send_json({"error": "forbidden"}, 403)
                    return
                if parsed.path == "/api/status":
                    self.send_json({
                        "monitor": service.monitor.status(),
                        "pipeline": service.pipeline.status(),
                        "config": service.config.public_dict(),
                    })
                    return
                if parsed.path == "/api/stats":
                    self.send_json(service.store.stats())
                    return
                if parsed.path == "/api/events":
                    params = parse_qs(parsed.query)
                    try:
                        limit = int(params.get("limit", ["60"])[0])
                    except ValueError:
                        limit = 60
                    source = params.get("source", [""])[0]
                    if source and source not in service.config.sources:
                        self.send_json({"error": "invalid_source"}, 400)
                        return
                    events = service.store.list_events(limit, source, params.get("query", [""])[0][:100])
                    self.send_json({"events": events})
                    return
                self.send_json({"error": "not_found"}, 404)

            def do_POST(self) -> None:
                if not self.allowed():
                    self.send_json({"error": "forbidden"}, 403)
                    return
                if urlparse(self.path).path != "/api/test":
                    self.send_json({"error": "not_found"}, 404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length > 1024:
                        raise ValueError("request_too_large")
                    if length:
                        self.rfile.read(length)
                    notified, notification_error = service.pipeline.notifier.send(
                        "Agent 秘书台测试",
                        "通知和语音链路已经连接，后续 Agent 完成任务时会在这里汇报。",
                        "本地测试",
                    )
                    speech = service.pipeline.speaker.speak("秘书台已经连接。之后有任务完成，我会及时向你汇报。")
                    self.send_json({
                        "ok": True,
                        "notified": notified,
                        "notification_error": notification_error,
                        "speech_provider": speech.provider,
                        "fallback_used": speech.fallback_used,
                    })
                except Exception as error:
                    self.send_json({"error": getattr(error, "code", type(error).__name__)}, 500)

        self.server = ThreadingHTTPServer((self.config.web_host, self.config.web_port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, name="secretary-web", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread:
            self.thread.join(timeout=2)
            self.thread = None
