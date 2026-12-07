"""Repository for configured archive sources (root folders and managed uploads)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database

VALID_DELETE_POLICIES = ("auto_delete", "keep_missing")


def _row_to_source(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["folder_domain_map"] = json.loads(d.pop("folder_domain_map_json", "{}") or "{}")
    d["default_tags"] = json.loads(d.pop("default_tags_json", "[]") or "[]")
    d["enabled"] = bool(d.get("enabled", 1))
    d["watch_enabled"] = bool(d.get("watch_enabled", 1))
    d["delete_policy"] = str(d.get("delete_policy") or "auto_delete")
    return d


class SourcesRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_sources(self) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT s.*,
                       COUNT(i.id) AS item_count,
                       SUM(CASE WHEN i.availability = 'available' THEN 1 ELSE 0 END) AS available_count,
                       SUM(CASE WHEN i.availability = 'missing' THEN 1 ELSE 0 END) AS missing_count,
                       SUM(CASE WHEN i.availability = 'offline' THEN 1 ELSE 0 END) AS offline_count
                FROM sources s
                LEFT JOIN items i ON i.source_id = s.id AND i.parent_item_id IS NULL
                GROUP BY s.id
                ORDER BY s.created_at DESC
                """
            ).fetchall()
            out = []
            for r in rows:
                src = _row_to_source(r)
                src["item_count"] = int(src.get("item_count") or 0)
                src["available_count"] = int(src.get("available_count") or 0)
                src["missing_count"] = int(src.get("missing_count") or 0)
                src["offline_count"] = int(src.get("offline_count") or 0)
                out.append(src)
            return out

    def get(self, source_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                """
                SELECT s.*,
                       COUNT(i.id) AS item_count
                FROM sources s
                LEFT JOIN items i ON i.source_id = s.id AND i.parent_item_id IS NULL
                WHERE s.id = ?
                GROUP BY s.id
                """,
                (source_id,),
            ).fetchone()
            if not row:
                return None
            src = _row_to_source(row)
            src["item_count"] = int(src.get("item_count") or 0)
            return src

    def get_by_root_path(self, root_path: str) -> dict[str, Any] | None:
        normalized = str(Path(root_path).expanduser().resolve())
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM sources WHERE root_path = ?", (normalized,)).fetchone()
            return _row_to_source(row) if row else None

    def create(
        self,
        *,
        name: str,
        root_path: str,
        mode: str = "reference",
        default_domain: str | None = None,
        folder_domain_map: dict[str, str] | None = None,
        default_tags: list[str] | None = None,
        enabled: bool = True,
        watch_enabled: bool = True,
        delete_policy: str = "auto_delete",
    ) -> dict[str, Any]:
        if mode not in ("reference", "managed_upload"):
            raise ValueError(f"Invalid source mode: {mode}")
        if delete_policy not in VALID_DELETE_POLICIES:
            raise ValueError(f"Invalid delete_policy: {delete_policy}")
        resolved = str(Path(root_path).expanduser().resolve())
        source_id = uuid.uuid4().hex
        now = utc_now_iso()
        with self.db.write() as conn:
            existing = conn.execute("SELECT id FROM sources WHERE root_path = ?", (resolved,)).fetchone()
            if existing:
                raise ValueError(f"Source already registered for path: {resolved}")
            conn.execute(
                """
                INSERT INTO sources (
                    id, name, root_path, mode, default_domain,
                    folder_domain_map_json, default_tags_json, enabled,
                    watch_enabled, delete_policy, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id,
                    name.strip() or Path(resolved).name,
                    resolved,
                    mode,
                    default_domain.strip() if default_domain and default_domain.strip() else None,
                    json.dumps(folder_domain_map or {}, ensure_ascii=False),
                    json.dumps(default_tags or [], ensure_ascii=False),
                    1 if enabled else 0,
                    1 if watch_enabled else 0,
                    delete_policy,
                    now,
                ),
            )
        return self.get(source_id)  # type: ignore[return-value]

    def update(
        self,
        source_id: str,
        *,
        name: str | None = None,
        default_domain: str | None = ...,  # type: ignore[assignment]
        folder_domain_map: dict[str, str] | None = None,
        default_tags: list[str] | None = None,
        enabled: bool | None = None,
        watch_enabled: bool | None = None,
        delete_policy: str | None = None,
    ) -> dict[str, Any] | None:
        current = self.get(source_id)
        if not current:
            return None
        if delete_policy is not None and delete_policy not in VALID_DELETE_POLICIES:
            raise ValueError(f"Invalid delete_policy: {delete_policy}")
        new_name = name.strip() if name is not None and name.strip() else current["name"]
        new_domain = (
            current["default_domain"]
            if default_domain is ...
            else (default_domain.strip() if default_domain and default_domain.strip() else None)
        )
        new_map = folder_domain_map if folder_domain_map is not None else current["folder_domain_map"]
        new_tags = default_tags if default_tags is not None else current["default_tags"]
        new_enabled = enabled if enabled is not None else current["enabled"]
        new_watch = watch_enabled if watch_enabled is not None else current["watch_enabled"]
        new_delete_policy = delete_policy if delete_policy is not None else current["delete_policy"]
        with self.db.write() as conn:
            conn.execute(
                """
                UPDATE sources
                SET name = ?, default_domain = ?, folder_domain_map_json = ?,
                    default_tags_json = ?, enabled = ?, watch_enabled = ?, delete_policy = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_domain,
                    json.dumps(new_map, ensure_ascii=False),
                    json.dumps(new_tags, ensure_ascii=False),
                    1 if new_enabled else 0,
                    1 if new_watch else 0,
                    new_delete_policy,
                    source_id,
                ),
            )
        return self.get(source_id)

    def mark_scanned(self, source_id: str, scanned_at: str | None = None) -> None:
        ts = scanned_at or utc_now_iso()
        with self.db.write() as conn:
            conn.execute("UPDATE sources SET last_scanned_at = ? WHERE id = ?", (ts, source_id))

    def delete(self, source_id: str) -> bool:
        with self.db.write() as conn:
            # Clean FTS and vector rows for items under this source before cascade delete.
            item_ids = [
                row["id"]
                for row in conn.execute("SELECT id FROM items WHERE source_id = ?", (source_id,)).fetchall()
            ]
            has_vec = bool(
                conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'").fetchone()
            )
            for iid in item_ids:
                if has_vec:
                    cids = [r["id"] for r in conn.execute("SELECT id FROM chunks WHERE item_id = ?", (iid,)).fetchall()]
                    if cids:
                        ph = ",".join("?" for _ in cids)
                        conn.execute(f"DELETE FROM chunk_vectors WHERE chunk_id IN ({ph})", cids)
                conn.execute("DELETE FROM chunks_fts WHERE item_id = ?", (iid,))
            cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
            return cur.rowcount > 0
