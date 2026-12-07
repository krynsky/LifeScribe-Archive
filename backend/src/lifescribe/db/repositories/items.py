"""Repository for indexed items, path history, facets, chunks, FTS5 search, and manual annotations."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database

VALID_PRIVACY_LABELS = ("private", "shareable", "publishable", "restricted")
_DATE_YEAR_MONTH_RE = re.compile(r"^(\d{4})(?:-(\d{2}))?")


def normalize_tag(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).lower()


def parse_date_parts(date_value: str | None) -> tuple[int | None, int | None]:
    if not date_value:
        return None, None
    m = _DATE_YEAR_MONTH_RE.match(date_value.strip())
    if not m:
        return None, None
    year = int(m.group(1))
    month = int(m.group(2)) if m.group(2) else None
    if year < 1000 or year > 2999:
        return None, None
    if month is not None and not (1 <= month <= 12):
        month = None
    return year, month


def build_fts_query(raw_query: str) -> str:
    """Convert arbitrary user search text into a safe FTS5 MATCH query."""
    cleaned = raw_query.strip()
    if not cleaned:
        return ""
    # Extract quoted phrases and bare word tokens safely so FTS5 syntax chars cannot crash MATCH.
    tokens: list[str] = []
    for match in re.finditer(r'"([^"]+)"|([^\s"]+)', cleaned):
        phrase, word = match.group(1), match.group(2)
        if phrase:
            safe_phrase = re.sub(r"[^\w\s'-]", " ", phrase, flags=re.UNICODE).strip()
            if safe_phrase:
                tokens.append(f'"{safe_phrase}"')
        elif word:
            # Strip punctuation that breaks FTS5 syntax; keep alphanumeric/underscore terms.
            parts = re.findall(r"[\w]+", word, flags=re.UNICODE)
            for p in parts:
                if len(p) >= 2:
                    tokens.append(f'"{p}"*')
                else:
                    tokens.append(f'"{p}"')
    return " AND ".join(tokens)


def rebuild_item_fts(conn: sqlite3.Connection, item_id: str) -> None:
    """Rebuild all FTS5 rows for a single item from its current chunks, title, domain, and tags."""
    conn.execute("DELETE FROM chunks_fts WHERE item_id = ?", (item_id,))
    item = conn.execute(
        "SELECT id, title, domain, content_type, canonical_path, user_notes FROM items WHERE id = ?",
        (item_id,),
    ).fetchone()
    if not item:
        return
    tag_rows = conn.execute("SELECT value FROM item_tags WHERE item_id = ?", (item_id,)).fetchall()
    loc_rows = conn.execute(
        "SELECT country, region, city, place_label FROM item_locations WHERE item_id = ?",
        (item_id,),
    ).fetchall()
    tag_parts = [r["value"] for r in tag_rows]
    for lr in loc_rows:
        for col in ("country", "region", "city", "place_label"):
            if lr[col]:
                tag_parts.append(str(lr[col]))
    tags_text = " ".join(dict.fromkeys(tag_parts))

    chunk_rows = conn.execute(
        "SELECT id, text FROM chunks WHERE item_id = ? ORDER BY chunk_index ASC",
        (item_id,),
    ).fetchall()

    if chunk_rows:
        for idx, ch in enumerate(chunk_rows):
            text_val = ch["text"]
            if idx == 0 and item["user_notes"]:
                text_val = f"{text_val}\n{item['user_notes']}"
            conn.execute(
                """
                INSERT INTO chunks_fts (text, title, domain, content_type, tags_text, item_id, chunk_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    text_val,
                    item["title"],
                    item["domain"],
                    item["content_type"],
                    tags_text,
                    item["id"],
                    ch["id"],
                ),
            )
    else:
        fallback_text = " ".join(filter(None, [item["title"], item["user_notes"], tags_text, item["canonical_path"]]))
        conn.execute(
            """
            INSERT INTO chunks_fts (text, title, domain, content_type, tags_text, item_id, chunk_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fallback_text,
                item["title"],
                item["domain"],
                item["content_type"],
                tags_text,
                item["id"],
                0,
            ),
        )


def _row_to_item_summary(row: Any) -> dict[str, Any]:
    d = dict(row)
    if "metadata_json" in d:
        try:
            d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
        except json.JSONDecodeError:
            d["metadata"] = {}
    return d


class ItemsRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get_by_source_and_path(self, source_id: str, canonical_path: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                """
                SELECT * FROM items
                WHERE source_id = ? AND canonical_path = ? AND parent_item_id IS NULL
                """,
                (source_id, canonical_path),
            ).fetchone()
            return _row_to_item_summary(row) if row else None

    def list_top_level_for_source(self, source_id: str) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT id, source_id, content_hash, sidecar_hash, canonical_path,
                       file_size, file_mtime, file_dev, file_ino, media_fingerprint,
                       availability, missing_since, domain, domain_source,
                       privacy_label, user_notes, content_type, extension
                FROM items
                WHERE source_id = ? AND parent_item_id IS NULL
                """,
                (source_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_relink_candidates(self) -> list[dict[str, Any]]:
        """List missing/offline top-level items across all sources for cross-source move relinking."""
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT id, source_id, content_hash, sidecar_hash, canonical_path,
                       file_size, file_mtime, file_dev, file_ino, media_fingerprint,
                       availability, missing_since, domain, domain_source,
                       privacy_label, user_notes, content_type, extension
                FROM items
                WHERE parent_item_id IS NULL AND availability IN ('missing', 'offline')
                ORDER BY updated_at DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def list_missing_ids(self, source_id: str | None = None) -> list[str]:
        """Return IDs of top-level items currently marked 'missing' (never 'offline')."""
        with self.db.read() as conn:
            if source_id:
                rows = conn.execute(
                    "SELECT id FROM items WHERE source_id = ? AND parent_item_id IS NULL AND availability = 'missing'",
                    (source_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id FROM items WHERE parent_item_id IS NULL AND availability = 'missing'"
                ).fetchall()
            return [r["id"] for r in rows]

    def find_missing_by_hash(self, source_id: str, content_hash: str) -> dict[str, Any] | None:
        """Find a missing/offline top-level item with the same content_hash for move relinking."""
        with self.db.read() as conn:
            row = conn.execute(
                """
                SELECT * FROM items
                WHERE source_id = ? AND content_hash = ? AND parent_item_id IS NULL
                  AND availability IN ('missing', 'offline')
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (source_id, content_hash),
            ).fetchone()
            return _row_to_item_summary(row) if row else None

    def upsert_scanned_item(
        self,
        *,
        existing_item_id: str | None,
        source_id: str,
        parent_item_id: str | None,
        content_hash: str,
        sidecar_hash: str,
        canonical_path: str,
        title: str,
        extension: str,
        mime_type: str,
        file_size: int,
        file_mtime: float | None,
        file_dev: int | None = None,
        file_ino: int | None = None,
        media_fingerprint: str = "",
        extraction_status: str,
        extractor_name: str,
        warning: str,
        domain: str,
        domain_source: str,
        content_type: str,
        source_platform: str,
        privacy_label: str,
        primary_date: str | None,
        primary_date_type: str | None,
        word_count: int,
        duration_seconds: float | None,
        metadata: dict[str, Any],
        dates: list[dict[str, Any]],
        locations: list[dict[str, Any]],
        tags: list[dict[str, Any]],
        chunks: list[dict[str, Any]],
    ) -> str:
        """Insert or update an indexed item while preserving manual annotations, manual dates, and photo OCR chunks."""
        now = utc_now_iso()
        item_id = existing_item_id or uuid.uuid4().hex
        with self.db.write() as conn:
            existing = None
            preserved_ocr_chunks: list[dict[str, Any]] = []
            if existing_item_id:
                existing = conn.execute("SELECT * FROM items WHERE id = ?", (existing_item_id,)).fetchone()
                # Preserve existing Image OCR chunks on photo metadata refreshes when pixel content hasn't changed
                if existing and content_type == "photo":
                    old_fp = str(existing["media_fingerprint"] or "")
                    same_visual = (not old_fp) or (not media_fingerprint) or (old_fp == media_fingerprint)
                    if same_visual:
                        ocr_rows = conn.execute(
                            "SELECT locator, text, start_time_sec, end_time_sec FROM chunks WHERE item_id = ? AND lower(locator) LIKE '%ocr%' ORDER BY chunk_index ASC",
                            (existing_item_id,),
                        ).fetchall()
                        preserved_ocr_chunks = [dict(r) for r in ocr_rows]

            final_chunks = list(chunks)
            final_extraction_status = extraction_status
            final_word_count = word_count
            if preserved_ocr_chunks:
                final_chunks.extend(preserved_ocr_chunks)
                if final_extraction_status == "metadata_only":
                    final_extraction_status = "ready"
                final_word_count = sum(len(str(c.get("text", "")).split()) for c in final_chunks)

            if existing:
                # Preserve manual domain, privacy_label, user_notes, and manual primary_date!
                final_domain = existing["domain"] if existing["domain_source"] == "manual" else domain
                final_domain_source = "manual" if existing["domain_source"] == "manual" else domain_source
                final_privacy = existing["privacy_label"] or privacy_label
                manual_date_row = conn.execute(
                    "SELECT date_value, date_type FROM item_dates WHERE item_id = ? AND source = 'manual' ORDER BY id ASC LIMIT 1",
                    (item_id,),
                ).fetchone()
                final_primary_date = manual_date_row["date_value"] if manual_date_row else primary_date
                final_primary_date_type = manual_date_row["date_type"] if manual_date_row else primary_date_type
                final_fp = media_fingerprint or str(existing["media_fingerprint"] or "")

                # Clean old chunk_vectors for chunks that are about to be replaced
                has_vec = bool(
                    conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'").fetchone()
                )
                if has_vec:
                    old_cids = [r["id"] for r in conn.execute("SELECT id FROM chunks WHERE item_id = ?", (item_id,)).fetchall()]
                    if old_cids:
                        ph = ",".join("?" for _ in old_cids)
                        conn.execute(f"DELETE FROM chunk_vectors WHERE chunk_id IN ({ph})", old_cids)

                conn.execute(
                    """
                    UPDATE items
                    SET source_id = ?, content_hash = ?, sidecar_hash = ?, canonical_path = ?, title = ?,
                        extension = ?, mime_type = ?, file_size = ?, file_mtime = ?,
                        file_dev = ?, file_ino = ?, media_fingerprint = ?,
                        availability = 'available', missing_since = NULL,
                        extraction_status = ?, extractor_name = ?,
                        warning = ?, domain = ?, domain_source = ?, content_type = ?,
                        source_platform = ?, privacy_label = ?, primary_date = ?,
                        primary_date_type = ?, word_count = ?, duration_seconds = ?,
                        metadata_json = ?, embedding_status = 'pending', updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        source_id,
                        content_hash,
                        sidecar_hash,
                        canonical_path,
                        title,
                        extension,
                        mime_type,
                        file_size,
                        file_mtime,
                        file_dev,
                        file_ino,
                        final_fp,
                        final_extraction_status,
                        extractor_name,
                        warning,
                        final_domain,
                        final_domain_source,
                        content_type,
                        source_platform,
                        final_privacy,
                        final_primary_date,
                        final_primary_date_type,
                        final_word_count,
                        duration_seconds,
                        json.dumps(metadata, ensure_ascii=False, default=str),
                        now,
                        item_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO items (
                        id, source_id, parent_item_id, content_hash, sidecar_hash,
                        canonical_path, title, extension, mime_type, file_size, file_mtime,
                        file_dev, file_ino, media_fingerprint,
                        availability, missing_since, extraction_status, extractor_name, warning,
                        domain, domain_source, content_type, source_platform, privacy_label,
                        primary_date, primary_date_type, word_count, duration_seconds,
                        metadata_json, user_notes, embedding_status, imported_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'available', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'pending', ?, ?)
                    """,
                    (
                        item_id,
                        source_id,
                        parent_item_id,
                        content_hash,
                        sidecar_hash,
                        canonical_path,
                        title,
                        extension,
                        mime_type,
                        file_size,
                        file_mtime,
                        file_dev,
                        file_ino,
                        media_fingerprint,
                        final_extraction_status,
                        extractor_name,
                        warning,
                        domain,
                        domain_source,
                        content_type,
                        source_platform,
                        privacy_label,
                        primary_date,
                        primary_date_type,
                        final_word_count,
                        duration_seconds,
                        json.dumps(metadata, ensure_ascii=False, default=str),
                        now,
                        now,
                    ),
                )

            # Record current path in item_paths
            conn.execute(
                "UPDATE item_paths SET is_current = 0 WHERE item_id = ? AND path != ?",
                (item_id, canonical_path),
            )
            conn.execute(
                """
                INSERT INTO item_paths (item_id, path, source_id, is_current, first_seen_at, last_seen_at)
                VALUES (?, ?, ?, 1, ?, ?)
                ON CONFLICT(item_id, path) DO UPDATE SET is_current = 1, source_id = excluded.source_id, last_seen_at = excluded.last_seen_at
                """,
                (item_id, canonical_path, source_id, now, now),
            )

            # Replace auto-extracted dates, locations, tags (STRICTLY preserving source = 'manual')
            conn.execute("DELETE FROM item_dates WHERE item_id = ? AND source != 'manual'", (item_id,))
            for dt in dates:
                d_val = str(dt["date_value"]).strip()
                if not d_val:
                    continue
                yr, mo = parse_date_parts(d_val)
                conn.execute(
                    """
                    INSERT INTO item_dates (item_id, date_value, date_year, date_month, date_type, source)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (item_id, d_val, yr, mo, dt.get("date_type", "document_date"), dt.get("source", "document")),
                )

            conn.execute("DELETE FROM item_locations WHERE item_id = ? AND source != 'manual'", (item_id,))
            for loc in locations:
                conn.execute(
                    """
                    INSERT INTO item_locations (
                        item_id, latitude, longitude, country, region, city,
                        place_label, visited_at, source, verified
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        loc.get("latitude"),
                        loc.get("longitude"),
                        loc.get("country"),
                        loc.get("region"),
                        loc.get("city"),
                        loc.get("place_label"),
                        loc.get("visited_at"),
                        loc.get("source", "exif_gps"),
                        1 if loc.get("verified") else 0,
                    ),
                )

            conn.execute("DELETE FROM item_tags WHERE item_id = ? AND source != 'manual'", (item_id,))
            for tag in tags:
                raw_val = str(tag.get("value", "")).strip()
                if not raw_val:
                    continue
                norm = normalize_tag(raw_val)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO item_tags (
                        item_id, tag_type, value, normalized_value, source, verified
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        tag.get("tag_type", "keyword"),
                        raw_val,
                        norm,
                        tag.get("source", "export"),
                        1 if tag.get("verified") else 0,
                    ),
                )

            # Replace chunks and refresh FTS5
            conn.execute("DELETE FROM chunks WHERE item_id = ?", (item_id,))
            for idx, ch in enumerate(final_chunks):
                text = str(ch.get("text", "")).strip()
                if not text:
                    continue
                conn.execute(
                    """
                    INSERT INTO chunks (item_id, chunk_index, locator, text, start_time_sec, end_time_sec)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        idx,
                        str(ch.get("locator", f"Chunk {idx + 1}")),
                        text,
                        ch.get("start_time_sec"),
                        ch.get("end_time_sec"),
                    ),
                )

            rebuild_item_fts(conn, item_id)
        return item_id

    def delete_auto_children(self, parent_item_id: str) -> None:
        """Remove old auto-extracted child items before re-extracting a bundle (e.g. WordPress WXR, Outlook PST)."""
        with self.db.write() as conn:
            child_ids = [
                r["id"]
                for r in conn.execute("SELECT id FROM items WHERE parent_item_id = ?", (parent_item_id,)).fetchall()
            ]
            has_vec = bool(
                conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'").fetchone()
            )
            for i in range(0, len(child_ids), 500):
                batch_ids = child_ids[i : i + 500]
                ph = ",".join("?" for _ in batch_ids)
                if has_vec:
                    cids = [
                        r["id"]
                        for r in conn.execute(f"SELECT id FROM chunks WHERE item_id IN ({ph})", batch_ids).fetchall()
                    ]
                    for j in range(0, len(cids), 500):
                        cb = cids[j : j + 500]
                        ph_c = ",".join("?" for _ in cb)
                        conn.execute(f"DELETE FROM chunk_vectors WHERE chunk_id IN ({ph_c})", cb)
                conn.execute(f"DELETE FROM chunks_fts WHERE item_id IN ({ph})", batch_ids)
            conn.execute("DELETE FROM items WHERE parent_item_id = ?", (parent_item_id,))

    def insert_auto_children_batch(
        self,
        children: list[dict[str, Any]],
        *,
        batch_size: int = 400,
    ) -> int:
        """Insert auto-extracted child records in chunked transactions for fast PST/WXR ingestion."""
        if not children:
            return 0
        now = utc_now_iso()
        inserted = 0
        for start in range(0, len(children), batch_size):
            batch = children[start : start + batch_size]
            with self.db.write() as conn:
                for ch in batch:
                    item_id = uuid.uuid4().hex
                    conn.execute(
                        """
                        INSERT INTO items (
                            id, source_id, parent_item_id, content_hash, sidecar_hash,
                            canonical_path, title, extension, mime_type, file_size, file_mtime,
                            file_dev, file_ino, media_fingerprint,
                            availability, missing_since, extraction_status, extractor_name, warning,
                            domain, domain_source, content_type, source_platform, privacy_label,
                            primary_date, primary_date_type, word_count, duration_seconds,
                            metadata_json, user_notes, embedding_status, imported_at, updated_at
                        ) VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, 0, ?, NULL, NULL, '', 'available', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, '', 'pending', ?, ?)
                        """,
                        (
                            item_id,
                            ch["source_id"],
                            ch["parent_item_id"],
                            ch["content_hash"],
                            ch["canonical_path"],
                            ch["title"],
                            ch["extension"],
                            ch["mime_type"],
                            ch.get("file_mtime"),
                            ch["extraction_status"],
                            ch["extractor_name"],
                            ch.get("warning", ""),
                            ch["domain"],
                            ch["domain_source"],
                            ch["content_type"],
                            ch["source_platform"],
                            ch["privacy_label"],
                            ch.get("primary_date"),
                            ch.get("primary_date_type"),
                            ch.get("word_count", 0),
                            json.dumps(ch.get("metadata") or {}, ensure_ascii=False, default=str),
                            now,
                            now,
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO item_paths (item_id, path, source_id, is_current, first_seen_at, last_seen_at)
                        VALUES (?, ?, ?, 1, ?, ?)
                        ON CONFLICT(item_id, path) DO UPDATE SET is_current = 1, last_seen_at = excluded.last_seen_at
                        """,
                        (item_id, ch["canonical_path"], ch["source_id"], now, now),
                    )
                    for dt in ch.get("dates") or []:
                        d_val = str(dt["date_value"]).strip()
                        if not d_val:
                            continue
                        yr, mo = parse_date_parts(d_val)
                        conn.execute(
                            """
                            INSERT INTO item_dates (item_id, date_value, date_year, date_month, date_type, source)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (item_id, d_val, yr, mo, dt.get("date_type", "document_date"), dt.get("source", "export")),
                        )
                    for loc in ch.get("locations") or []:
                        conn.execute(
                            """
                            INSERT INTO item_locations (
                                item_id, latitude, longitude, country, region, city,
                                place_label, visited_at, source, verified
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item_id,
                                loc.get("latitude"),
                                loc.get("longitude"),
                                loc.get("country"),
                                loc.get("region"),
                                loc.get("city"),
                                loc.get("place_label"),
                                loc.get("visited_at"),
                                loc.get("source", "export"),
                                1 if loc.get("verified") else 0,
                            ),
                        )
                    for tag in ch.get("tags") or []:
                        raw_val = str(tag.get("value", "")).strip()
                        if not raw_val:
                            continue
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO item_tags (
                                item_id, tag_type, value, normalized_value, source, verified
                            ) VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item_id,
                                tag.get("tag_type", "keyword"),
                                raw_val,
                                normalize_tag(raw_val),
                                tag.get("source", "export"),
                                1 if tag.get("verified") else 0,
                            ),
                        )
                    for idx, chunk in enumerate(ch.get("chunks") or []):
                        text = str(chunk.get("text", "")).strip()
                        if not text:
                            continue
                        conn.execute(
                            """
                            INSERT INTO chunks (item_id, chunk_index, locator, text, start_time_sec, end_time_sec)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item_id,
                                idx,
                                str(chunk.get("locator", f"Chunk {idx + 1}")),
                                text,
                                chunk.get("start_time_sec"),
                                chunk.get("end_time_sec"),
                            ),
                        )
                    rebuild_item_fts(conn, item_id)
                    inserted += 1
        return inserted

    def delete_items(self, item_ids: list[str], *, thumbnails_dir: Path | None = None) -> dict[str, Any]:
        """Completely delete items and all imported data (children, FTS5, vectors, tags/dates/locations, orphan thumbnails)."""
        unique_ids = list(dict.fromkeys(iid for iid in item_ids if iid))
        if not unique_ids:
            return {"deleted": 0, "children_deleted": 0, "thumbnails_removed": 0}

        hashes_to_check: set[str] = set()
        deleted_count = 0
        children_deleted = 0

        with self.db.write() as conn:
            ph = ",".join("?" for _ in unique_ids)
            top_rows = conn.execute(
                f"SELECT id, content_hash FROM items WHERE id IN ({ph})",
                unique_ids,
            ).fetchall()
            if not top_rows:
                return {"deleted": 0, "children_deleted": 0, "thumbnails_removed": 0}

            existing_top_ids = [r["id"] for r in top_rows]
            for r in top_rows:
                if r["content_hash"]:
                    hashes_to_check.add(str(r["content_hash"]))

            ph_top = ",".join("?" for _ in existing_top_ids)
            child_rows = conn.execute(
                f"SELECT id, content_hash FROM items WHERE parent_item_id IN ({ph_top})",
                existing_top_ids,
            ).fetchall()
            child_ids = [r["id"] for r in child_rows]
            children_deleted = len(child_ids)

            all_ids = existing_top_ids + child_ids
            ph_all = ",".join("?" for _ in all_ids)

            # 1. Remove vectors from sqlite-vec virtual table if present
            has_vec = bool(
                conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'").fetchone()
            )
            if has_vec:
                chunk_ids = [
                    r["id"]
                    for r in conn.execute(f"SELECT id FROM chunks WHERE item_id IN ({ph_all})", all_ids).fetchall()
                ]
                for i in range(0, len(chunk_ids), 500):
                    batch = chunk_ids[i : i + 500]
                    ph_b = ",".join("?" for _ in batch)
                    conn.execute(f"DELETE FROM chunk_vectors WHERE chunk_id IN ({ph_b})", batch)

            # 2. Remove lexical FTS5 rows
            conn.execute(f"DELETE FROM chunks_fts WHERE item_id IN ({ph_all})", all_ids)

            # 3. Delete top-level items (FK ON DELETE CASCADE clears children, chunks, item_paths, item_dates, item_locations, item_tags, ai_suggestions)
            cur = conn.execute(f"DELETE FROM items WHERE id IN ({ph_top})", existing_top_ids)
            deleted_count = cur.rowcount

            # 4. Identify content hashes no longer referenced by any remaining item
            orphan_hashes: list[str] = []
            for h in hashes_to_check:
                still_used = conn.execute("SELECT 1 FROM items WHERE content_hash = ? LIMIT 1", (h,)).fetchone()
                if not still_used:
                    orphan_hashes.append(h)

        # 5. Remove orphan cached thumbnails outside the SQLite write lock
        thumbs_removed = 0
        if thumbnails_dir is not None and orphan_hashes:
            for h in orphan_hashes:
                thumb = thumbnails_dir / f"{h.replace(':', '_')}.jpg"
                try:
                    if thumb.is_file():
                        thumb.unlink(missing_ok=True)
                        thumbs_removed += 1
                except OSError:
                    continue

        return {
            "deleted": deleted_count,
            "children_deleted": children_deleted,
            "thumbnails_removed": thumbs_removed,
        }

    def relink_moved_item(
        self,
        *,
        item_id: str,
        source_id: str,
        new_path: str,
        new_title: str,
        file_size: int,
        file_mtime: float | None,
        sidecar_hash: str,
        file_dev: int | None = None,
        file_ino: int | None = None,
    ) -> None:
        """Re-link a moved/renamed file (same or cross-source) to its existing item_id, recording path history."""
        now = utc_now_iso()
        with self.db.write() as conn:
            old_row = conn.execute("SELECT canonical_path FROM items WHERE id = ?", (item_id,)).fetchone()
            old_path = old_row["canonical_path"] if old_row else ""
            conn.execute(
                """
                UPDATE items
                SET source_id = ?, canonical_path = ?, title = ?, file_size = ?, file_mtime = ?,
                    file_dev = COALESCE(?, file_dev), file_ino = COALESCE(?, file_ino),
                    sidecar_hash = ?, availability = 'available', missing_since = NULL, updated_at = ?
                WHERE id = ?
                """,
                (source_id, new_path, new_title, file_size, file_mtime, file_dev, file_ino, sidecar_hash, now, item_id),
            )
            # Also update child items' source_id, canonical_path prefix & availability if any
            children = conn.execute(
                "SELECT id, canonical_path FROM items WHERE parent_item_id = ?",
                (item_id,),
            ).fetchall()
            for ch in children:
                ch_path = str(ch["canonical_path"] or "")
                if old_path and ch_path.startswith(old_path + "#"):
                    new_ch_path = new_path + ch_path[len(old_path) :]
                else:
                    new_ch_path = ch_path
                conn.execute(
                    "UPDATE items SET source_id = ?, canonical_path = ?, availability = 'available', missing_since = NULL, updated_at = ? WHERE id = ?",
                    (source_id, new_ch_path, now, ch["id"]),
                )
            conn.execute(
                "UPDATE item_paths SET is_current = 0 WHERE item_id = ? AND path != ?",
                (item_id, new_path),
            )
            conn.execute(
                """
                INSERT INTO item_paths (item_id, path, source_id, is_current, first_seen_at, last_seen_at)
                VALUES (?, ?, ?, 1, ?, ?)
                ON CONFLICT(item_id, path) DO UPDATE SET is_current = 1, source_id = excluded.source_id, last_seen_at = excluded.last_seen_at
                """,
                (item_id, new_path, source_id, now, now),
            )
            rebuild_item_fts(conn, item_id)

    def relink_moved_directory(
        self,
        *,
        source_id: str,
        old_dir: str,
        new_dir: str,
    ) -> int:
        """Atomically relink all indexed items under a moved/renamed directory to their new paths."""
        old_prefix = old_dir.rstrip("\\/")
        new_prefix = new_dir.rstrip("\\/")
        if not old_prefix or not new_prefix or old_prefix == new_prefix:
            return 0
        now = utc_now_iso()
        relinked = 0
        with self.db.write() as conn:
            rows = conn.execute(
                """
                SELECT id, canonical_path FROM items
                WHERE source_id = ? AND parent_item_id IS NULL
                  AND (canonical_path LIKE ? OR canonical_path LIKE ?)
                """,
                (source_id, old_prefix + "\\%", old_prefix + "/%"),
            ).fetchall()
            for row in rows:
                old_p = str(row["canonical_path"])
                suffix = old_p[len(old_prefix) :]
                new_p = new_prefix + suffix
                new_p_resolved = str(Path(new_p))
                conn.execute(
                    """
                    UPDATE items
                    SET canonical_path = ?, availability = 'available', missing_since = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_p_resolved, now, row["id"]),
                )
                # Update child paths too (e.g. WXR posts)
                children = conn.execute(
                    "SELECT id, canonical_path FROM items WHERE parent_item_id = ?",
                    (row["id"],),
                ).fetchall()
                for ch in children:
                    ch_p = str(ch["canonical_path"] or "")
                    if ch_p.startswith(old_p + "#"):
                        conn.execute(
                            "UPDATE items SET canonical_path = ?, availability = 'available', missing_since = NULL, updated_at = ? WHERE id = ?",
                            (new_p_resolved + ch_p[len(old_p) :], now, ch["id"]),
                        )
                conn.execute(
                    "UPDATE item_paths SET is_current = 0 WHERE item_id = ? AND path != ?",
                    (row["id"], new_p_resolved),
                )
                conn.execute(
                    """
                    INSERT INTO item_paths (item_id, path, source_id, is_current, first_seen_at, last_seen_at)
                    VALUES (?, ?, ?, 1, ?, ?)
                    ON CONFLICT(item_id, path) DO UPDATE SET is_current = 1, last_seen_at = excluded.last_seen_at
                    """,
                    (row["id"], new_p_resolved, source_id, now, now),
                )
                rebuild_item_fts(conn, row["id"])
                relinked += 1
        return relinked

    def mark_availability(self, item_ids: list[str], availability: str) -> int:
        if not item_ids:
            return 0
        if availability not in ("available", "missing", "offline"):
            raise ValueError(f"Invalid availability: {availability}")
        now = utc_now_iso()
        with self.db.write() as conn:
            placeholders = ",".join("?" for _ in item_ids)
            if availability == "missing":
                cur = conn.execute(
                    f"UPDATE items SET availability = ?, missing_since = COALESCE(missing_since, ?), updated_at = ? WHERE id IN ({placeholders}) OR parent_item_id IN ({placeholders})",
                    [availability, now, now, *item_ids, *item_ids],
                )
            elif availability == "available":
                cur = conn.execute(
                    f"UPDATE items SET availability = ?, missing_since = NULL, updated_at = ? WHERE id IN ({placeholders}) OR parent_item_id IN ({placeholders})",
                    [availability, now, *item_ids, *item_ids],
                )
            else:
                cur = conn.execute(
                    f"UPDATE items SET availability = ?, updated_at = ? WHERE id IN ({placeholders}) OR parent_item_id IN ({placeholders})",
                    [availability, now, *item_ids, *item_ids],
                )
            if availability in ("missing", "offline"):
                conn.execute(
                    f"UPDATE item_paths SET is_current = 0 WHERE item_id IN ({placeholders})",
                    item_ids,
                )
            return cur.rowcount

    def mark_source_offline(self, source_id: str) -> int:
        now = utc_now_iso()
        with self.db.write() as conn:
            cur = conn.execute(
                "UPDATE items SET availability = 'offline', updated_at = ? WHERE source_id = ? AND availability != 'offline'",
                (now, source_id),
            )
            return cur.rowcount

    def get_detail(self, item_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                """
                SELECT i.*, s.name AS source_name, s.root_path AS source_root_path, s.mode AS source_mode
                FROM items i
                JOIN sources s ON s.id = i.source_id
                WHERE i.id = ?
                """,
                (item_id,),
            ).fetchone()
            if not row:
                return None
            item = _row_to_item_summary(row)
            item["paths"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT path, source_id, is_current, first_seen_at, last_seen_at FROM item_paths WHERE item_id = ? ORDER BY is_current DESC, last_seen_at DESC",
                    (item_id,),
                ).fetchall()
            ]
            item["dates"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, date_value, date_year, date_month, date_type, source FROM item_dates WHERE item_id = ? ORDER BY date_value ASC",
                    (item_id,),
                ).fetchall()
            ]
            item["locations"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, latitude, longitude, country, region, city, place_label, visited_at, source, verified FROM item_locations WHERE item_id = ? ORDER BY visited_at ASC, id ASC",
                    (item_id,),
                ).fetchall()
            ]
            item["tags"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, tag_type, value, normalized_value, source, verified FROM item_tags WHERE item_id = ? ORDER BY source = 'manual' DESC, tag_type ASC, value ASC",
                    (item_id,),
                ).fetchall()
            ]
            item["chunks"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, chunk_index, locator, text, start_time_sec, end_time_sec FROM chunks WHERE item_id = ? ORDER BY chunk_index ASC LIMIT 200",
                    (item_id,),
                ).fetchall()
            ]
            item["children"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, title, content_type, primary_date, word_count FROM items WHERE parent_item_id = ? ORDER BY primary_date DESC, title ASC LIMIT 200",
                    (item_id,),
                ).fetchall()
            ]
            return item

    def update_manual_annotations(
        self,
        item_id: str,
        *,
        domain: str | None = None,
        privacy_label: str | None = None,
        user_notes: str | None = None,
        manual_tags: list[dict[str, str]] | None = None,
        manual_dates: list[dict[str, str]] | None = None,
        manual_locations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        if privacy_label is not None and privacy_label not in VALID_PRIVACY_LABELS:
            raise ValueError(f"Invalid privacy_label: {privacy_label}")
        now = utc_now_iso()
        with self.db.write() as conn:
            row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return None

            new_domain = row["domain"]
            new_domain_source = row["domain_source"]
            if domain is not None and domain.strip():
                new_domain = domain.strip()
                new_domain_source = "manual"

            new_privacy = privacy_label if privacy_label is not None else row["privacy_label"]
            new_notes = user_notes if user_notes is not None else row["user_notes"]

            conn.execute(
                """
                UPDATE items
                SET domain = ?, domain_source = ?, privacy_label = ?, user_notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_domain, new_domain_source, new_privacy, new_notes, now, item_id),
            )

            if manual_tags is not None:
                conn.execute("DELETE FROM item_tags WHERE item_id = ? AND source = 'manual'", (item_id,))
                for tag in manual_tags:
                    val = str(tag.get("value", "")).strip()
                    if not val:
                        continue
                    tag_type = str(tag.get("tag_type", "keyword")).strip() or "keyword"
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO item_tags (item_id, tag_type, value, normalized_value, source, verified)
                        VALUES (?, ?, ?, ?, 'manual', 1)
                        """,
                        (item_id, tag_type, val, normalize_tag(val)),
                    )

            if manual_dates is not None:
                conn.execute("DELETE FROM item_dates WHERE item_id = ? AND source = 'manual'", (item_id,))
                first_manual_date: tuple[str, str] | None = None
                for dt in manual_dates:
                    d_val = str(dt.get("date_value", "")).strip()
                    if not d_val:
                        continue
                    d_type = str(dt.get("date_type", "document_date")).strip() or "document_date"
                    yr, mo = parse_date_parts(d_val)
                    conn.execute(
                        """
                        INSERT INTO item_dates (item_id, date_value, date_year, date_month, date_type, source)
                        VALUES (?, ?, ?, ?, ?, 'manual')
                        """,
                        (item_id, d_val, yr, mo, d_type),
                    )
                    if first_manual_date is None:
                        first_manual_date = (d_val, d_type)
                if first_manual_date:
                    conn.execute(
                        "UPDATE items SET primary_date = ?, primary_date_type = ? WHERE id = ?",
                        (first_manual_date[0], first_manual_date[1], item_id),
                    )

            if manual_locations is not None:
                conn.execute("DELETE FROM item_locations WHERE item_id = ? AND source = 'manual'", (item_id,))
                for loc in manual_locations:
                    conn.execute(
                        """
                        INSERT INTO item_locations (
                            item_id, latitude, longitude, country, region, city,
                            place_label, visited_at, source, verified
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'manual', 1)
                        """,
                        (
                            item_id,
                            loc.get("latitude"),
                            loc.get("longitude"),
                            loc.get("country"),
                            loc.get("region"),
                            loc.get("city"),
                            loc.get("place_label"),
                            loc.get("visited_at"),
                        ),
                    )

            rebuild_item_fts(conn, item_id)
        return self.get_detail(item_id)

    def bulk_triage(
        self,
        item_ids: list[str],
        *,
        domain: str | None = None,
        privacy_label: str | None = None,
        add_tags: list[dict[str, str]] | None = None,
        remove_tags: list[str] | None = None,
    ) -> int:
        if not item_ids:
            return 0
        if privacy_label is not None and privacy_label not in VALID_PRIVACY_LABELS:
            raise ValueError(f"Invalid privacy_label: {privacy_label}")
        now = utc_now_iso()
        updated = 0
        with self.db.write() as conn:
            for item_id in dict.fromkeys(item_ids):
                exists = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
                if not exists:
                    continue
                if domain is not None and domain.strip():
                    conn.execute(
                        "UPDATE items SET domain = ?, domain_source = 'manual', updated_at = ? WHERE id = ?",
                        (domain.strip(), now, item_id),
                    )
                if privacy_label is not None:
                    conn.execute(
                        "UPDATE items SET privacy_label = ?, updated_at = ? WHERE id = ?",
                        (privacy_label, now, item_id),
                    )
                if add_tags:
                    for tag in add_tags:
                        val = str(tag.get("value", "")).strip()
                        if not val:
                            continue
                        tag_type = str(tag.get("tag_type", "keyword")).strip() or "keyword"
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO item_tags (item_id, tag_type, value, normalized_value, source, verified)
                            VALUES (?, ?, ?, ?, 'manual', 1)
                            """,
                            (item_id, tag_type, val, normalize_tag(val)),
                        )
                if remove_tags:
                    for raw in remove_tags:
                        norm = normalize_tag(raw)
                        if norm:
                            conn.execute(
                                "DELETE FROM item_tags WHERE item_id = ? AND normalized_value = ? AND source = 'manual'",
                                (item_id, norm),
                            )
                rebuild_item_fts(conn, item_id)
                updated += 1
        return updated

    def search_items(
        self,
        *,
        q: str = "",
        domain: str | None = None,
        content_type: str | None = None,
        source_platform: str | None = None,
        extraction_status: str | None = None,
        availability: str | None = None,
        source_id: str | None = None,
        privacy_label: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        city: str | None = None,
        tag: str | None = None,
        tag_type: str | None = None,
        unclassified_only: bool = False,
        include_children: bool = True,
        sort: str = "relevance",
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        where_clauses: list[str] = []
        params: list[Any] = []

        if not include_children:
            where_clauses.append("i.parent_item_id IS NULL")
        if domain:
            where_clauses.append("i.domain = ?")
            params.append(domain)
        if unclassified_only:
            where_clauses.append("i.domain IN ('Unclassified', 'Misc')")
        if content_type:
            where_clauses.append("i.content_type = ?")
            params.append(content_type)
        if source_platform:
            where_clauses.append("i.source_platform = ?")
            params.append(source_platform)
        if extraction_status:
            where_clauses.append("i.extraction_status = ?")
            params.append(extraction_status)
        if availability:
            where_clauses.append("i.availability = ?")
            params.append(availability)
        if source_id:
            where_clauses.append("i.source_id = ?")
            params.append(source_id)
        if privacy_label:
            where_clauses.append("i.privacy_label = ?")
            params.append(privacy_label)
        if year_from is not None:
            where_clauses.append(
                """
                (
                    (i.primary_date IS NOT NULL AND CAST(substr(i.primary_date, 1, 4) AS INTEGER) >= ?)
                    OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = i.id AND d.date_year >= ?)
                )
                """
            )
            params.extend([year_from, year_from])
        if year_to is not None:
            where_clauses.append(
                """
                (
                    (i.primary_date IS NOT NULL AND CAST(substr(i.primary_date, 1, 4) AS INTEGER) <= ?)
                    OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = i.id AND d.date_year <= ?)
                )
                """
            )
            params.extend([year_to, year_to])
        if country:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM item_locations l WHERE l.item_id = i.id AND lower(l.country) = lower(?))"
            )
            params.append(country)
        if city:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM item_locations l WHERE l.item_id = i.id AND lower(l.city) = lower(?))"
            )
            params.append(city)
        if tag:
            if tag_type:
                where_clauses.append(
                    "EXISTS (SELECT 1 FROM item_tags t WHERE t.item_id = i.id AND t.tag_type = ? AND t.normalized_value = ?)"
                )
                params.extend([tag_type, normalize_tag(tag)])
            else:
                where_clauses.append(
                    "EXISTS (SELECT 1 FROM item_tags t WHERE t.item_id = i.id AND t.normalized_value = ?)"
                )
                params.append(normalize_tag(tag))

        fts_query = build_fts_query(q)
        with self.db.read() as conn:
            if fts_query:
                where_sql = (" AND " + " AND ".join(where_clauses)) if where_clauses else ""
                order_sql = self._order_clause(sort, has_fts=True)
                count_sql = f"""
                    WITH raw_hits AS (
                        SELECT item_id
                        FROM chunks_fts
                        WHERE chunks_fts MATCH ?
                    ),
                    fts_hits AS (
                        SELECT DISTINCT item_id FROM raw_hits
                    )
                    SELECT COUNT(*)
                    FROM fts_hits f
                    JOIN items i ON i.id = f.item_id
                    WHERE 1=1 {where_sql}
                """
                total = int(conn.execute(count_sql, [fts_query, *params]).fetchone()[0])

                data_sql = f"""
                    WITH raw_hits AS MATERIALIZED (
                        SELECT item_id,
                               bm25(chunks_fts, 1.0, 2.5, 1.5, 1.2, 2.0) AS rank,
                               snippet(chunks_fts, 0, '[', ']', '...', 24) AS snippet
                        FROM chunks_fts
                        WHERE chunks_fts MATCH ?
                    ),
                    fts_hits AS (
                        SELECT item_id,
                               MIN(rank) AS rank,
                               snippet
                        FROM raw_hits
                        GROUP BY item_id
                    )
                    SELECT i.id, i.source_id, i.parent_item_id, i.content_hash, i.canonical_path,
                           i.title, i.extension, i.mime_type, i.file_size, i.availability,
                           i.extraction_status, i.extractor_name, i.warning, i.domain, i.domain_source,
                           i.content_type, i.source_platform, i.privacy_label, i.primary_date,
                           i.primary_date_type, i.word_count, i.duration_seconds, i.user_notes,
                           i.imported_at, i.updated_at, f.snippet AS match_snippet, f.rank AS match_rank
                    FROM fts_hits f
                    JOIN items i ON i.id = f.item_id
                    WHERE 1=1 {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                """
                rows = conn.execute(data_sql, [fts_query, *params, limit, offset]).fetchall()
            else:
                where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
                order_sql = self._order_clause(sort, has_fts=False)
                total = int(conn.execute(f"SELECT COUNT(*) FROM items i {where_sql}", params).fetchone()[0])
                data_sql = f"""
                    SELECT i.id, i.source_id, i.parent_item_id, i.content_hash, i.canonical_path,
                           i.title, i.extension, i.mime_type, i.file_size, i.availability,
                           i.extraction_status, i.extractor_name, i.warning, i.domain, i.domain_source,
                           i.content_type, i.source_platform, i.privacy_label, i.primary_date,
                           i.primary_date_type, i.word_count, i.duration_seconds, i.user_notes,
                           i.imported_at, i.updated_at, NULL AS match_snippet, NULL AS match_rank
                    FROM items i
                    {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                """
                rows = conn.execute(data_sql, [*params, limit, offset]).fetchall()

            items = [dict(r) for r in rows]
            if items:
                ids = [it["id"] for it in items]
                placeholders = ",".join("?" for _ in ids)
                tag_rows = conn.execute(
                    f"SELECT item_id, tag_type, value, source, verified FROM item_tags WHERE item_id IN ({placeholders}) ORDER BY source = 'manual' DESC, value ASC",
                    ids,
                ).fetchall()
                loc_rows = conn.execute(
                    f"SELECT item_id, country, city, place_label FROM item_locations WHERE item_id IN ({placeholders})",
                    ids,
                ).fetchall()
                tags_by_item: dict[str, list[dict[str, Any]]] = {iid: [] for iid in ids}
                for tr in tag_rows:
                    tags_by_item[tr["item_id"]].append(dict(tr))
                locs_by_item: dict[str, list[dict[str, Any]]] = {iid: [] for iid in ids}
                for lr in loc_rows:
                    locs_by_item[lr["item_id"]].append(dict(lr))
                for it in items:
                    it["tags"] = tags_by_item[it["id"]][:12]
                    # Compact unique place labels
                    seen_places: list[str] = []
                    for loc in locs_by_item[it["id"]]:
                        label = ", ".join(filter(None, [loc["city"], loc["country"]])) or loc["place_label"]
                        if label and label not in seen_places:
                            seen_places.append(label)
                    it["places"] = seen_places[:4]

        return {
            "total": total,
            "offset": offset,
            "limit": limit,
            "items": items,
        }

    def _order_clause(self, sort: str, *, has_fts: bool) -> str:
        if sort == "relevance" and has_fts:
            return "f.rank ASC, i.primary_date DESC, i.updated_at DESC"
        if sort == "date_asc":
            return "CASE WHEN i.primary_date IS NULL THEN 1 ELSE 0 END ASC, i.primary_date ASC, i.title ASC"
        if sort == "date_desc":
            return "CASE WHEN i.primary_date IS NULL THEN 1 ELSE 0 END ASC, i.primary_date DESC, i.title ASC"
        if sort == "title_asc":
            return "lower(i.title) ASC"
        if sort == "size_desc":
            return "i.file_size DESC, i.title ASC"
        return "i.updated_at DESC, i.title ASC"

    def get_facets(self) -> dict[str, Any]:
        with self.db.read() as conn:
            def counts(sql: str) -> list[dict[str, Any]]:
                return [{"value": r[0], "count": int(r[1])} for r in conn.execute(sql).fetchall() if r[0] is not None]

            total_items = int(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])
            total_chunks = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
            total_sources = int(conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0])
            return {
                "totals": {
                    "items": total_items,
                    "chunks": total_chunks,
                    "sources": total_sources,
                },
                "domains": counts("SELECT domain, COUNT(*) FROM items GROUP BY domain ORDER BY COUNT(*) DESC, domain ASC"),
                "content_types": counts(
                    "SELECT content_type, COUNT(*) FROM items GROUP BY content_type ORDER BY COUNT(*) DESC, content_type ASC"
                ),
                "source_platforms": counts(
                    "SELECT source_platform, COUNT(*) FROM items GROUP BY source_platform ORDER BY COUNT(*) DESC, source_platform ASC"
                ),
                "extraction_statuses": counts(
                    "SELECT extraction_status, COUNT(*) FROM items GROUP BY extraction_status ORDER BY COUNT(*) DESC"
                ),
                "availability": counts(
                    "SELECT availability, COUNT(*) FROM items GROUP BY availability ORDER BY COUNT(*) DESC"
                ),
                "countries": counts(
                    "SELECT country, COUNT(DISTINCT item_id) FROM item_locations WHERE country IS NOT NULL AND country != '' GROUP BY country ORDER BY COUNT(DISTINCT item_id) DESC, country ASC LIMIT 50"
                ),
                "years": counts(
                    "SELECT date_year, COUNT(DISTINCT item_id) FROM item_dates WHERE date_year IS NOT NULL GROUP BY date_year ORDER BY date_year DESC"
                ),
                "top_tags": [
                    {"tag_type": r[0], "value": r[1], "count": int(r[2])}
                    for r in conn.execute(
                        """
                        SELECT tag_type, MIN(value) AS label, COUNT(DISTINCT item_id) AS cnt
                        FROM item_tags
                        GROUP BY tag_type, normalized_value
                        ORDER BY cnt DESC, label ASC
                        LIMIT 40
                        """
                    ).fetchall()
                ],
            }
