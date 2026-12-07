"""Repository for multi-turn chat sessions and messages."""

from __future__ import annotations

import json
import uuid
from typing import Any

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database


def _row_to_message(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["citations"] = json.loads(d.pop("citations_json", "[]") or "[]")
    d["tool_calls"] = json.loads(d.pop("tool_calls_json", "[]") or "[]")
    return d


class ChatRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT s.*, COUNT(m.id) AS message_count
                FROM chat_sessions s
                LEFT JOIN chat_messages m ON m.session_id = s.id
                GROUP BY s.id
                ORDER BY s.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                item = dict(r)
                item["message_count"] = int(item.get("message_count") or 0)
                out.append(item)
            return out

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session_id,)).fetchone()
            if not row:
                return None
            msgs = [
                _row_to_message(m)
                for m in conn.execute(
                    "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
                    (session_id,),
                ).fetchall()
            ]
            session = dict(row)
            session["messages"] = msgs
            return session

    def create_session(
        self,
        *,
        title: str,
        provider_id: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex
        now = utc_now_iso()
        clean_title = (title or "New Chat").strip()[:80] or "New Chat"
        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO chat_sessions (id, title, provider_id, model, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sid, clean_title, provider_id, model, now, now),
            )
        return self.get_session(sid)  # type: ignore[return-value]

    def append_message(
        self,
        session_id: str,
        *,
        role: str,
        content: str,
        reasoning_content: str = "",
        citations: list[dict[str, Any]] | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        mid = uuid.uuid4().hex
        now = utc_now_iso()
        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO chat_messages (
                    id, session_id, role, content, reasoning_content,
                    citations_json, tool_calls_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    session_id,
                    role,
                    content,
                    reasoning_content,
                    json.dumps(citations or [], ensure_ascii=False),
                    json.dumps(tool_calls or [], ensure_ascii=False),
                    now,
                ),
            )
            conn.execute("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        return {
            "id": mid,
            "session_id": session_id,
            "role": role,
            "content": content,
            "reasoning_content": reasoning_content,
            "citations": citations or [],
            "tool_calls": tool_calls or [],
            "created_at": now,
        }

    def delete_session(self, session_id: str) -> bool:
        with self.db.write() as conn:
            cur = conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
            return cur.rowcount > 0
