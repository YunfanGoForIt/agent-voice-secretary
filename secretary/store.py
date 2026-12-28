from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


EVENT_FIELDS = {
    "status", "briefing", "notified", "llm_provider", "llm_model",
    "prompt_tokens", "completion_tokens", "total_tokens", "tokens_estimated",
    "tts_provider", "tts_model", "tts_chars", "fallback_used", "error",
    "duration_ms", "updated_at",
}


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.write_lock = threading.Lock()
        with self.connect() as db:
            db.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    session_path TEXT NOT NULL,
                    workspace TEXT,
                    title TEXT,
                    summary TEXT NOT NULL,
                    briefing TEXT NOT NULL DEFAULT '',
                    context_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    notified INTEGER NOT NULL DEFAULT 0,
                    llm_provider TEXT NOT NULL DEFAULT '',
                    llm_model TEXT NOT NULL DEFAULT '',
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    tokens_estimated INTEGER NOT NULL DEFAULT 0,
                    tts_provider TEXT NOT NULL DEFAULT '',
                    tts_model TEXT NOT NULL DEFAULT '',
                    tts_chars INTEGER NOT NULL DEFAULT 0,
                    fallback_used INTEGER NOT NULL DEFAULT 0,
                    error TEXT NOT NULL DEFAULT '',
                    duration_ms INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_events_source ON events(source, created_at DESC);
                """
            )

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.path), timeout=20)
        db.row_factory = sqlite3.Row
        return db

    def create_event(self, completion: Any) -> Dict[str, Any]:
        event_id = uuid.uuid4().hex
        now = time.time()
        values = (
            event_id, completion.source, completion.source_name, completion.session_id,
            completion.session_path, completion.workspace, completion.title,
            completion.summary, "", json.dumps(completion.context, ensure_ascii=False),
            "queued", now, now,
        )
        with self.write_lock, self.connect() as db:
            db.execute(
                """INSERT INTO events (
                    id, source, source_name, session_id, session_path, workspace,
                    title, summary, briefing, context_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                values,
            )
        return self.get_event(event_id) or {}

    def update_event(self, event_id: str, **fields: Any) -> None:
        selected = {key: value for key, value in fields.items() if key in EVENT_FIELDS}
        selected["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in selected)
        values = list(selected.values()) + [event_id]
        with self.write_lock, self.connect() as db:
            db.execute(f"UPDATE events SET {assignments} WHERE id = ?", values)

    def recover_interrupted(self) -> int:
        with self.write_lock, self.connect() as db:
            cursor = db.execute(
                """UPDATE events SET status = 'error', error = 'service_interrupted',
                    updated_at = ? WHERE status IN ('queued', 'briefing', 'ready', 'speaking')""",
                (time.time(),),
            )
            return cursor.rowcount

    def row_dict(self, row: sqlite3.Row, include_context: bool = True) -> Dict[str, Any]:
        item = dict(row)
        if include_context:
            try:
                item["context"] = json.loads(item.pop("context_json"))
            except (ValueError, TypeError):
                item["context"] = []
        else:
            item.pop("context_json", None)
        for key in ("notified", "tokens_estimated", "fallback_used"):
            item[key] = bool(item.get(key))
        item["created_at_iso"] = datetime.fromtimestamp(item["created_at"]).astimezone().isoformat(timespec="seconds")
        return item

    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return self.row_dict(row) if row else None

    def list_events(self, limit: int = 60, source: str = "", query: str = "") -> List[Dict[str, Any]]:
        clauses: List[str] = []
        values: List[Any] = []
        if source:
            clauses.append("source = ?")
            values.append(source)
        if query:
            clauses.append("(title LIKE ? OR summary LIKE ? OR briefing LIKE ? OR session_id LIKE ?)")
            pattern = f"%{query}%"
            values.extend([pattern] * 4)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(max(1, min(200, limit)))
        with self.connect() as db:
            rows = db.execute(
                f"SELECT * FROM events {where} ORDER BY created_at DESC LIMIT ?",
                values,
            ).fetchall()
        return [self.row_dict(row) for row in rows]

    def stats(self) -> Dict[str, Any]:
        now = datetime.now().astimezone()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        week = today - 6 * 86400
        with self.connect() as db:
            totals = db.execute(
                """SELECT COUNT(*) AS events,
                    SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS completed,
                    SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS failed,
                    SUM(CASE WHEN notified = 1 THEN 1 ELSE 0 END) AS notified,
                    SUM(CASE WHEN briefing != '' THEN 1 ELSE 0 END) AS briefed,
                    SUM(prompt_tokens) AS prompt_tokens,
                    SUM(completion_tokens) AS completion_tokens,
                    SUM(total_tokens) AS total_tokens,
                    SUM(tts_chars) AS tts_chars,
                    SUM(duration_ms) AS processing_ms
                    FROM events WHERE created_at >= ?""",
                (today,),
            ).fetchone()
            all_time = db.execute(
                """SELECT COUNT(*) AS events, SUM(total_tokens) AS total_tokens,
                    SUM(tts_chars) AS tts_chars FROM events"""
            ).fetchone()
            sources = db.execute(
                """SELECT source, source_name, COUNT(*) AS events,
                    SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS completed,
                    SUM(total_tokens) AS tokens, SUM(tts_chars) AS tts_chars
                    FROM events GROUP BY source, source_name ORDER BY events DESC"""
            ).fetchall()
            models = db.execute(
                """SELECT llm_model, COUNT(*) AS calls, SUM(prompt_tokens) AS prompt_tokens,
                    SUM(completion_tokens) AS completion_tokens, SUM(total_tokens) AS total_tokens,
                    MAX(tokens_estimated) AS estimated
                    FROM events WHERE llm_model != '' GROUP BY llm_model ORDER BY total_tokens DESC"""
            ).fetchall()
            daily = db.execute(
                """SELECT date(created_at, 'unixepoch', 'localtime') AS day,
                    COUNT(*) AS events, SUM(total_tokens) AS tokens, SUM(tts_chars) AS tts_chars
                    FROM events WHERE created_at >= ? GROUP BY day ORDER BY day""",
                (week,),
            ).fetchall()
            statuses = db.execute(
                "SELECT status, COUNT(*) AS count FROM events GROUP BY status"
            ).fetchall()
        return {
            "today": {key: int(totals[key] or 0) for key in totals.keys()},
            "all_time": {key: int(all_time[key] or 0) for key in all_time.keys()},
            "by_source": [dict(row) for row in sources],
            "by_model": [{key: int(value or 0) if key != "llm_model" else value for key, value in dict(row).items()} for row in models],
            "daily": [{key: int(value or 0) if key != "day" else value for key, value in dict(row).items()} for row in daily],
            "by_status": {row["status"]: row["count"] for row in statuses},
            "generated_at": now.isoformat(timespec="seconds"),
        }
