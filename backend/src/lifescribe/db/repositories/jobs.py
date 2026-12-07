"""Repository for background jobs (scan, reclassify, embed, migrate, ai_classify)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database


def _row_to_job(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
    return d


class JobsRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, job_type: str, payload: dict[str, Any] | None = None, status: str = "queued") -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        now = utc_now_iso()
        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, job_type, status, payload_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job_id, job_type, status, json.dumps(payload or {}, ensure_ascii=False), now, now),
            )
        return self.get(job_id)  # type: ignore[return-value]

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return _row_to_job(row) if row else None

    def list_jobs(self, limit: int = 50, job_type: str | None = None) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            if job_type:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE job_type = ? ORDER BY created_at DESC LIMIT ?",
                    (job_type, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [_row_to_job(r) for r in rows]

    def update(
        self,
        job_id: str,
        *,
        status: str | None = None,
        payload_patch: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self.db.write() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            current_status = status if status is not None else row["status"]
            payload = json.loads(row["payload_json"] or "{}")
            if payload_patch:
                payload.update(payload_patch)
            conn.execute(
                "UPDATE jobs SET status = ?, payload_json = ?, updated_at = ? WHERE id = ?",
                (current_status, json.dumps(payload, ensure_ascii=False), now, job_id),
            )
        return self.get(job_id)

    def mark_interrupted_on_startup(self) -> int:
        now = utc_now_iso()
        with self.db.write() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = 'interrupted', updated_at = ?
                WHERE status IN ('queued', 'running')
                """,
                (now,),
            )
            return cur.rowcount
