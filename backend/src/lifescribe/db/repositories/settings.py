"""Repository for application key-value settings and customizable Life Domains stored in SQLite."""

from __future__ import annotations

import json
from typing import Any

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import normalize_tag, rebuild_item_fts

DEFAULT_LIFE_DOMAINS: tuple[str, ...] = (
    "Bookmarks",
    "Communication",
    "Finance",
    "Genealogy",
    "Health",
    "Knowledge",
    "Location",
    "Media",
    "Misc",
    "Social Media",
    "Sports",
    "Websites",
    "Work",
    "Unclassified",
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "generate_thumbnails": True,
    "use_exiftool": True,
    "default_privacy_label": "private",
    "scan_hidden_files": False,
    "auto_watch_enabled": True,
    "watch_debounce_seconds": 2.5,
    "auto_scan_on_startup": True,
    "default_delete_policy": "auto_delete",
    "mass_delete_guard_threshold": 50,
}

DOMAINS_KEY = "life_domains"
TAGS_KEY = "managed_tags"
VALID_TAG_TYPES = ("keyword", "person", "place", "topic", "category")


def _normalize_managed_tags(raw: list[dict[str, Any] | str]) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    cleaned: list[dict[str, str]] = []
    for entry in raw:
        if isinstance(entry, str):
            ttype = "keyword"
            val = entry.strip()
        elif isinstance(entry, dict):
            ttype = str(entry.get("tag_type", "keyword")).strip().lower() or "keyword"
            if ttype not in VALID_TAG_TYPES:
                ttype = "keyword"
            val = str(entry.get("value", "")).strip()
        else:
            continue
        if not val or len(val) > 120:
            continue
        key = (ttype, normalize_tag(val))
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"tag_type": ttype, "value": val})
    cleaned.sort(key=lambda t: (t["tag_type"], t["value"].lower()))
    return cleaned


def _normalize_domains(raw: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for entry in raw:
        val = str(entry or "").strip()
        if not val or len(val) > 80:
            continue
        key = val.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(val)
    if "unclassified" not in seen:
        cleaned.append("Unclassified")
    return cleaned


class SettingsRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get_all(self) -> dict[str, Any]:
        result = dict(DEFAULT_SETTINGS)
        with self.db.read() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
            for row in rows:
                if row["key"] in (DOMAINS_KEY, TAGS_KEY):
                    continue
                try:
                    result[row["key"]] = json.loads(row["value_json"])
                except json.JSONDecodeError:
                    result[row["key"]] = row["value_json"]
        return result

    def get(self, key: str, default: Any = None) -> Any:
        with self.db.read() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
            if not row:
                return DEFAULT_SETTINGS.get(key, default)
            try:
                return json.loads(row["value_json"])
            except json.JSONDecodeError:
                return row["value_json"]

    def set_many(self, values: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self.db.write() as conn:
            for key, value in values.items():
                conn.execute(
                    """
                    INSERT INTO settings (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (key, json.dumps(value, ensure_ascii=False), now),
                )
        return self.get_all()

    def get_domains(self) -> list[str]:
        stored = self.get(DOMAINS_KEY)
        if isinstance(stored, list) and stored:
            return _normalize_domains([str(x) for x in stored])
        return list(DEFAULT_LIFE_DOMAINS)

    def save_domains(self, domains: list[str]) -> list[str]:
        cleaned = _normalize_domains(domains)
        if not cleaned:
            raise ValueError("At least one Life Domain is required.")
        self.set_many({DOMAINS_KEY: cleaned})
        return cleaned

    def reset_domains(self) -> list[str]:
        return self.save_domains(list(DEFAULT_LIFE_DOMAINS))

    def rename_domain(self, old_name: str, new_name: str) -> dict[str, Any]:
        """Rename a Life Domain in settings and propagate to existing items, sources, and saved rules."""
        old_clean = old_name.strip()
        new_clean = new_name.strip()
        if not old_clean or not new_clean:
            raise ValueError("Both old and new domain names are required.")
        if old_clean.lower() == "unclassified":
            raise ValueError("'Unclassified' is the built-in fallback domain and cannot be renamed.")
        if len(new_clean) > 80:
            raise ValueError("Domain name must be 80 characters or fewer.")

        current = self.get_domains()
        updated_list = [new_clean if d.lower() == old_clean.lower() else d for d in current]
        if not any(d.lower() == new_clean.lower() for d in updated_list):
            updated_list.append(new_clean)
        final_domains = _normalize_domains(updated_list)

        now = utc_now_iso()
        items_updated = 0
        sources_updated = 0
        rules_updated = 0

        with self.db.write() as conn:
            # 1. Persist updated domains list
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (DOMAINS_KEY, json.dumps(final_domains, ensure_ascii=False), now),
            )

            # 2. Update items + FTS5
            item_ids = [
                r["id"]
                for r in conn.execute("SELECT id FROM items WHERE domain = ?", (old_clean,)).fetchall()
            ]
            if item_ids:
                conn.execute(
                    "UPDATE items SET domain = ?, updated_at = ? WHERE domain = ?",
                    (new_clean, now, old_clean),
                )
                for iid in item_ids:
                    rebuild_item_fts(conn, iid)
                items_updated = len(item_ids)

            # 3. Update sources (default_domain & folder_domain_map_json)
            for srow in conn.execute("SELECT id, default_domain, folder_domain_map_json FROM sources").fetchall():
                changed = False
                new_def = srow["default_domain"]
                if new_def == old_clean:
                    new_def = new_clean
                    changed = True
                fmap = json.loads(srow["folder_domain_map_json"] or "{}")
                for k, v in list(fmap.items()):
                    if v == old_clean:
                        fmap[k] = new_clean
                        changed = True
                if changed:
                    conn.execute(
                        "UPDATE sources SET default_domain = ?, folder_domain_map_json = ? WHERE id = ?",
                        (new_def, json.dumps(fmap, ensure_ascii=False), srow["id"]),
                    )
                    sources_updated += 1

            # 4. Update saved classification rules
            for rrow in conn.execute("SELECT id, conditions_json, actions_json FROM classification_rules").fetchall():
                changed = False
                conds = json.loads(rrow["conditions_json"] or "{}")
                acts = json.loads(rrow["actions_json"] or "{}")
                if isinstance(conds.get("domain_in"), list):
                    new_din = [new_clean if d == old_clean else d for d in conds["domain_in"]]
                    if new_din != conds["domain_in"]:
                        conds["domain_in"] = new_din
                        changed = True
                if acts.get("set_domain") == old_clean:
                    acts["set_domain"] = new_clean
                    changed = True
                if changed:
                    conn.execute(
                        "UPDATE classification_rules SET conditions_json = ?, actions_json = ? WHERE id = ?",
                        (json.dumps(conds, ensure_ascii=False), json.dumps(acts, ensure_ascii=False), rrow["id"]),
                    )
                    rules_updated += 1

        return {
            "domains": final_domains,
            "items_updated": items_updated,
            "sources_updated": sources_updated,
            "rules_updated": rules_updated,
        }

    def get_managed_tags(self) -> list[dict[str, str]]:
        stored = self.get(TAGS_KEY)
        if isinstance(stored, list):
            return _normalize_managed_tags(stored)
        return []

    def save_managed_tags(self, tags: list[dict[str, Any] | str]) -> list[dict[str, str]]:
        cleaned = _normalize_managed_tags(tags)
        self.set_many({TAGS_KEY: cleaned})
        return cleaned

    def get_tags_overview(
        self,
        *,
        q: str = "",
        tag_type: str | None = None,
        sort: str = "count_desc",
        offset: int = 0,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Return curated managed tags plus paginated, searchable archive tags."""
        managed = self.get_managed_tags()
        where_parts: list[str] = []
        params: list[Any] = []
        if tag_type:
            where_parts.append("tag_type = ?")
            params.append(tag_type)
        if q.strip():
            where_parts.append("(normalized_value LIKE ? OR lower(value) LIKE ?)")
            like = f"%{q.strip().lower()}%"
            params.extend([like, like])
        where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

        order_sql = "label COLLATE NOCASE ASC" if sort == "alpha_asc" else "item_count DESC, label COLLATE NOCASE ASC"

        with self.db.read() as conn:
            total_row = conn.execute(
                f"""
                SELECT COUNT(*) FROM (
                    SELECT 1 FROM item_tags {where_sql} GROUP BY tag_type, normalized_value
                )
                """,
                params,
            ).fetchone()
            used_total = int(total_row[0]) if total_row else 0

            type_rows = conn.execute(
                """
                SELECT tag_type, COUNT(*) AS cnt FROM (
                    SELECT tag_type, normalized_value FROM item_tags GROUP BY tag_type, normalized_value
                ) GROUP BY tag_type
                """
            ).fetchall()
            type_counts = {r["tag_type"]: int(r["cnt"]) for r in type_rows}

            rows = conn.execute(
                f"""
                SELECT tag_type,
                       MIN(value) AS label,
                       normalized_value,
                       COUNT(DISTINCT item_id) AS item_count,
                       GROUP_CONCAT(DISTINCT source) AS sources
                FROM item_tags
                {where_sql}
                GROUP BY tag_type, normalized_value
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()
            used = [
                {
                    "tag_type": r["tag_type"],
                    "value": r["label"],
                    "normalized_value": r["normalized_value"],
                    "item_count": int(r["item_count"]),
                    "sources": sorted(set((r["sources"] or "").split(","))) if r["sources"] else [],
                }
                for r in rows
            ]
        return {
            "managed_tags": managed,
            "used_tags": used,
            "used_total": used_total,
            "type_counts": type_counts,
            "offset": offset,
            "limit": limit,
        }

    def bulk_merge_tags(
        self,
        source_tags: list[dict[str, str]],
        target_value: str,
        target_tag_type: str = "keyword",
    ) -> dict[str, Any]:
        """Merge multiple tags into one canonical tag across items, sources, rules, and vocabulary."""
        if not source_tags:
            raise ValueError("Select at least one tag to merge.")
        total_items = 0
        total_sources = 0
        total_rules = 0
        for st in source_tags:
            val = str(st.get("value", "")).strip()
            ttype = st.get("tag_type")
            if not val:
                continue
            res = self.rename_or_merge_tag(
                val,
                target_value,
                tag_type=ttype,
                new_tag_type=target_tag_type,
            )
            total_items += res["items_updated"]
            total_sources += res["sources_updated"]
            total_rules += res["rules_updated"]
        return {
            "target_value": target_value.strip(),
            "target_tag_type": target_tag_type,
            "merged_count": len(source_tags),
            "items_updated": total_items,
            "sources_updated": total_sources,
            "rules_updated": total_rules,
        }

    def bulk_delete_tags(
        self,
        tags: list[dict[str, str]],
        *,
        remove_from_items: bool = True,
    ) -> dict[str, Any]:
        """Delete multiple tags from curated vocabulary and optionally from indexed items."""
        if not tags:
            raise ValueError("Select at least one tag to delete.")
        total_items = 0
        for t in tags:
            val = str(t.get("value", "")).strip()
            ttype = t.get("tag_type")
            if not val:
                continue
            res = self.delete_tag(val, tag_type=ttype, remove_from_items=remove_from_items)
            total_items += res["items_updated"]
        return {"deleted_count": len(tags), "items_updated": total_items}

    def rename_or_merge_tag(
        self,
        old_value: str,
        new_value: str,
        *,
        tag_type: str | None = None,
        new_tag_type: str | None = None,
    ) -> dict[str, Any]:
        """Rename or merge a tag across curated vocabulary, indexed items, sources, and saved rules."""
        old_clean = old_value.strip()
        new_clean = new_value.strip()
        if not old_clean or not new_clean:
            raise ValueError("Both old and new tag names are required.")
        if len(new_clean) > 120:
            raise ValueError("Tag name must be 120 characters or fewer.")
        if new_tag_type and new_tag_type not in VALID_TAG_TYPES:
            raise ValueError(f"Invalid tag_type: {new_tag_type}")

        old_norm = normalize_tag(old_clean)
        new_norm = normalize_tag(new_clean)
        now = utc_now_iso()

        # 1. Update curated managed_tags list
        managed = self.get_managed_tags()
        next_managed: list[dict[str, str]] = []
        matched_in_managed = False
        for t in managed:
            if normalize_tag(t["value"]) == old_norm and (tag_type is None or t["tag_type"] == tag_type):
                next_managed.append({"tag_type": new_tag_type or t["tag_type"], "value": new_clean})
                matched_in_managed = True
            else:
                next_managed.append(t)
        if not matched_in_managed:
            next_managed.append({"tag_type": new_tag_type or tag_type or "keyword", "value": new_clean})
        final_managed = _normalize_managed_tags(next_managed)

        items_updated = 0
        sources_updated = 0
        rules_updated = 0

        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (TAGS_KEY, json.dumps(final_managed, ensure_ascii=False), now),
            )

            # 2. Rename/merge in item_tags without violating UNIQUE(item_id, tag_type, normalized_value, source)
            if tag_type:
                tag_rows = conn.execute(
                    "SELECT id, item_id, tag_type, source, verified FROM item_tags WHERE normalized_value = ? AND tag_type = ?",
                    (old_norm, tag_type),
                ).fetchall()
            else:
                tag_rows = conn.execute(
                    "SELECT id, item_id, tag_type, source, verified FROM item_tags WHERE normalized_value = ?",
                    (old_norm,),
                ).fetchall()

            affected_items: set[str] = set()
            for tr in tag_rows:
                target_type = new_tag_type or tr["tag_type"]
                conn.execute("DELETE FROM item_tags WHERE id = ?", (tr["id"],))
                conn.execute(
                    """
                    INSERT OR IGNORE INTO item_tags (item_id, tag_type, value, normalized_value, source, verified)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (tr["item_id"], target_type, new_clean, new_norm, tr["source"], tr["verified"]),
                )
                affected_items.add(tr["item_id"])

            for iid in affected_items:
                rebuild_item_fts(conn, iid)
            items_updated = len(affected_items)

            # 3. Update sources.default_tags_json
            for srow in conn.execute("SELECT id, default_tags_json FROM sources").fetchall():
                dtags = json.loads(srow["default_tags_json"] or "[]")
                if not isinstance(dtags, list):
                    continue
                new_dtags = [new_clean if normalize_tag(str(x)) == old_norm else x for x in dtags]
                # Deduplicate preserving order
                dedup = list(dict.fromkeys(new_dtags))
                if dedup != dtags:
                    conn.execute(
                        "UPDATE sources SET default_tags_json = ? WHERE id = ?",
                        (json.dumps(dedup, ensure_ascii=False), srow["id"]),
                    )
                    sources_updated += 1

            # 4. Update saved classification_rules
            for rrow in conn.execute("SELECT id, conditions_json, actions_json FROM classification_rules").fetchall():
                changed = False
                conds = json.loads(rrow["conditions_json"] or "{}")
                acts = json.loads(rrow["actions_json"] or "{}")
                tp = conds.get("tag_present")
                if isinstance(tp, str) and normalize_tag(tp) == old_norm:
                    conds["tag_present"] = new_clean
                    changed = True
                elif isinstance(tp, list):
                    new_tp = [new_clean if normalize_tag(str(x)) == old_norm else x for x in tp]
                    if new_tp != tp:
                        conds["tag_present"] = new_tp
                        changed = True

                atags = acts.get("add_tags")
                if isinstance(atags, list):
                    new_atags = []
                    for entry in atags:
                        if isinstance(entry, str) and normalize_tag(entry) == old_norm:
                            new_atags.append(new_clean)
                            changed = True
                        elif isinstance(entry, dict) and normalize_tag(str(entry.get("value", ""))) == old_norm:
                            new_atags.append({**entry, "value": new_clean, "tag_type": new_tag_type or entry.get("tag_type", "keyword")})
                            changed = True
                        else:
                            new_atags.append(entry)
                    if changed:
                        acts["add_tags"] = new_atags

                if changed:
                    conn.execute(
                        "UPDATE classification_rules SET conditions_json = ?, actions_json = ? WHERE id = ?",
                        (json.dumps(conds, ensure_ascii=False), json.dumps(acts, ensure_ascii=False), rrow["id"]),
                    )
                    rules_updated += 1

        overview = self.get_tags_overview()
        return {
            **overview,
            "items_updated": items_updated,
            "sources_updated": sources_updated,
            "rules_updated": rules_updated,
        }

    def delete_tag(
        self,
        value: str,
        *,
        tag_type: str | None = None,
        remove_from_items: bool = False,
    ) -> dict[str, Any]:
        """Remove a tag from curated vocabulary and optionally from indexed items."""
        norm = normalize_tag(value)
        if not norm:
            raise ValueError("Tag value is required.")

        managed = self.get_managed_tags()
        filtered = [
            t
            for t in managed
            if not (normalize_tag(t["value"]) == norm and (tag_type is None or t["tag_type"] == tag_type))
        ]
        self.save_managed_tags(filtered)

        items_updated = 0
        if remove_from_items:
            with self.db.write() as conn:
                if tag_type:
                    affected = [
                        r["item_id"]
                        for r in conn.execute(
                            "SELECT DISTINCT item_id FROM item_tags WHERE normalized_value = ? AND tag_type = ?",
                            (norm, tag_type),
                        ).fetchall()
                    ]
                    conn.execute(
                        "DELETE FROM item_tags WHERE normalized_value = ? AND tag_type = ?",
                        (norm, tag_type),
                    )
                else:
                    affected = [
                        r["item_id"]
                        for r in conn.execute(
                            "SELECT DISTINCT item_id FROM item_tags WHERE normalized_value = ?",
                            (norm,),
                        ).fetchall()
                    ]
                    conn.execute("DELETE FROM item_tags WHERE normalized_value = ?", (norm,))
                for iid in affected:
                    rebuild_item_fts(conn, iid)
                items_updated = len(affected)

        overview = self.get_tags_overview()
        return {**overview, "items_updated": items_updated}
