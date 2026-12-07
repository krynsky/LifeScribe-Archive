"""One-way Obsidian Markdown vault exporter and portable LifeScribe JSON exporter."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database

_INVALID_FS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
)


def _safe_filename(name: str, *, fallback: str = "item", max_len: int = 84) -> str:
    cleaned = _INVALID_FS_CHARS.sub(" ", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().strip(".")
    if not cleaned:
        cleaned = fallback
    if cleaned.lower() in _RESERVED_WIN_NAMES:
        cleaned = f"{cleaned}_note"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or fallback


def _yaml_escape(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
    return f'"{escaped}"'


def _query_export_items(
    db: Database,
    *,
    domain: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    include_restricted: bool = False,
    limit: int = 2000,
) -> list[dict[str, Any]]:
    clauses: list[str] = ["1=1"]
    params: list[Any] = []
    if domain:
        clauses.append("i.domain = ?")
        params.append(domain)
    if not include_restricted:
        clauses.append("i.privacy_label != 'restricted'")
    if year_from is not None:
        clauses.append(
            """(
                (i.primary_date IS NOT NULL AND CAST(substr(i.primary_date, 1, 4) AS INTEGER) >= ?)
                OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = i.id AND d.date_year >= ?)
            )"""
        )
        params.extend([year_from, year_from])
    if year_to is not None:
        clauses.append(
            """(
                (i.primary_date IS NOT NULL AND CAST(substr(i.primary_date, 1, 4) AS INTEGER) <= ?)
                OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = i.id AND d.date_year <= ?)
            )"""
        )
        params.extend([year_to, year_to])

    capped = max(1, min(int(limit or 2000), 10000))
    where_sql = " AND ".join(clauses)
    with db.read() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT i.id, i.title, i.domain, i.content_type, i.source_platform,
                       i.privacy_label, i.primary_date, i.primary_date_type,
                       i.canonical_path, i.word_count, i.user_notes, i.availability
                FROM items i
                WHERE {where_sql}
                ORDER BY i.domain ASC, COALESCE(i.primary_date, '0000') DESC, i.title ASC
                LIMIT ?
                """,
                [*params, capped],
            ).fetchall()
        ]
        if not rows:
            return []

        ids = [r["id"] for r in rows]
        placeholders = ",".join("?" for _ in ids)

        tags_by_item: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for tr in conn.execute(
            f"SELECT item_id, tag_type, value, verified FROM item_tags WHERE item_id IN ({placeholders})",
            ids,
        ).fetchall():
            tags_by_item[tr["item_id"]].append(dict(tr))

        locs_by_item: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for lr in conn.execute(
            f"""
            SELECT item_id, country, region, city, place_label, latitude, longitude, visited_at
            FROM item_locations
            WHERE item_id IN ({placeholders})
            LIMIT 20000
            """,
            ids,
        ).fetchall():
            locs_by_item[lr["item_id"]].append(dict(lr))

        for r in rows:
            r["tags"] = tags_by_item.get(r["id"], [])
            r["locations"] = locs_by_item.get(r["id"], [])
    return rows


def export_obsidian_vault(
    db: Database,
    target_dir: str | Path,
    *,
    protected_roots: list[Path] | None = None,
    domain: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    include_restricted: bool = False,
    include_chunks: bool = True,
    limit: int = 2000,
) -> dict[str, Any]:
    """One-way export of filtered archive items into Obsidian-ready Markdown notes with YAML frontmatter."""
    raw_target = str(target_dir).strip()
    if not raw_target:
        raise ValueError("Target export folder is required.")
    dest = Path(raw_target).expanduser().resolve()

    # Safety guard: never write into indexed user source roots or LifeScribe internal data_dir
    for root in protected_roots or []:
        try:
            r_resolved = root.resolve()
            if dest == r_resolved or dest.is_relative_to(r_resolved) or r_resolved.is_relative_to(dest):
                raise ValueError(
                    f"Refusing to export into protected folder '{r_resolved}'. Choose a separate output folder."
                )
        except OSError:
            continue

    items = _query_export_items(
        db,
        domain=domain,
        year_from=year_from,
        year_to=year_to,
        include_restricted=include_restricted,
        limit=limit,
    )
    dest.mkdir(parents=True, exist_ok=True)

    chunks_by_item: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if include_chunks and items:
        ids = [it["id"] for it in items]
        with db.read() as conn:
            # Batch IN queries to avoid SQLite variable limits
            for i in range(0, len(ids), 400):
                batch = ids[i : i + 400]
                ph = ",".join("?" for _ in batch)
                for cr in conn.execute(
                    f"""
                    SELECT item_id, locator, text
                    FROM chunks
                    WHERE item_id IN ({ph})
                    ORDER BY item_id, chunk_index ASC
                    """,
                    batch,
                ).fetchall():
                    if len(chunks_by_item[cr["item_id"]]) < 25:
                        chunks_by_item[cr["item_id"]].append(dict(cr))

    used_paths: set[Path] = set()
    toc_by_domain: dict[str, list[tuple[str, str]]] = defaultdict(list)
    files_written = 0

    for it in items:
        dom_folder = _safe_filename(it["domain"] or "Unclassified", fallback="Unclassified", max_len=48)
        dom_dir = dest / dom_folder
        dom_dir.mkdir(parents=True, exist_ok=True)

        date_prefix = (it["primary_date"] or "")[:10]
        base_title = _safe_filename(it["title"], fallback="Untitled", max_len=72)
        stem = f"{date_prefix} - {base_title}" if date_prefix else base_title
        out_path = dom_dir / f"{stem}.md"
        if out_path in used_paths:
            out_path = dom_dir / f"{stem} ({it['id'][:6]}).md"
        used_paths.add(out_path)

        tag_values = list(dict.fromkeys(str(t["value"]).strip() for t in it["tags"] if str(t["value"]).strip()))[:30]
        people_values = list(
            dict.fromkeys(
                str(t["value"]).strip() for t in it["tags"] if t.get("tag_type") == "person" and str(t["value"]).strip()
            )
        )[:20]
        place_values = list(
            dict.fromkeys(
                ", ".join(filter(None, [loc.get("city"), loc.get("country")])) or str(loc.get("place_label") or "")
                for loc in it["locations"]
            )
        )
        place_values = [p for p in place_values if p][:15]

        fm_lines = [
            "---",
            f"archive_item_id: {_yaml_escape(it['id'])}",
            f"title: {_yaml_escape(it['title'])}",
            f"domain: {_yaml_escape(it['domain'])}",
            f"content_type: {_yaml_escape(it['content_type'])}",
            f"source_platform: {_yaml_escape(it['source_platform'])}",
            f"privacy: {_yaml_escape(it['privacy_label'])}",
        ]
        if it["primary_date"]:
            fm_lines.append(f"event_date: {_yaml_escape(it['primary_date'][:19])}")
        fm_lines.append(f"source_path: {_yaml_escape(it['canonical_path'])}")
        if tag_values:
            fm_lines.append("tags:")
            for tv in tag_values:
                fm_lines.append(f"  - {_yaml_escape(tv)}")
        if people_values:
            fm_lines.append("people:")
            for pv in people_values:
                fm_lines.append(f"  - {_yaml_escape(pv)}")
        if place_values:
            fm_lines.append("places:")
            for pl in place_values:
                fm_lines.append(f"  - {_yaml_escape(pl)}")
        fm_lines.append("---")

        body_lines = [
            f"# {it['title']}",
            "",
            f"- **Domain:** [[{it['domain']}]]",
            f"- **Date:** {it['primary_date'][:10] if it['primary_date'] else 'Undated'}",
            f"- **Type:** `{it['content_type']}` ({it['source_platform']})",
        ]
        if place_values:
            body_lines.append("- **Places:** " + ", ".join(f"[[{p}]]" for p in place_values[:8]))
        if people_values:
            body_lines.append("- **People:** " + ", ".join(f"[[{p}]]" for p in people_values[:8]))
        body_lines.append(f"- **Original File:** `{it['canonical_path']}`")

        if it.get("user_notes"):
            body_lines.extend(["", "## Notes", "", str(it["user_notes"]).strip()])

        item_chunks = chunks_by_item.get(it["id"], [])
        if item_chunks:
            body_lines.extend(["", "## Extracted Content", ""])
            for ch in item_chunks:
                loc = str(ch.get("locator") or "").strip()
                if loc:
                    body_lines.append(f"### {loc}")
                body_lines.append(str(ch.get("text") or "").strip())
                body_lines.append("")

        out_path.write_text("\n".join(fm_lines) + "\n\n" + "\n".join(body_lines).rstrip() + "\n", encoding="utf-8")
        rel_link = f"{dom_folder}/{out_path.stem}"
        toc_by_domain[it["domain"]].append((rel_link, f"{date_prefix + ' — ' if date_prefix else ''}{it['title']}"))
        files_written += 1

    # Write Map of Content index file
    moc_lines = [
        "# LifeScribe Archive — Obsidian Export Index",
        "",
        f"- **Exported At:** {utc_now_iso()}",
        f"- **Items Exported:** {files_written}",
        f"- **Restricted Items Included:** {'Yes' if include_restricted else 'No'}",
        "",
    ]
    for dom in sorted(toc_by_domain.keys()):
        entries = toc_by_domain[dom]
        moc_lines.append(f"## {dom} ({len(entries)})")
        moc_lines.append("")
        for rel_link, label in entries[:500]:
            moc_lines.append(f"- [[{rel_link}|{label}]]")
        moc_lines.append("")
    index_path = dest / "_LifeScribe_Index.md"
    index_path.write_text("\n".join(moc_lines), encoding="utf-8")

    return {
        "target_dir": str(dest),
        "index_file": str(index_path),
        "files_written": files_written,
        "domains_count": len(toc_by_domain),
        "include_restricted": include_restricted,
        "exported_at": utc_now_iso(),
    }


def build_portable_json_export(
    db: Database,
    *,
    domain: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    include_restricted: bool = False,
    include_chunks: bool = False,
    limit: int = 5000,
) -> dict[str, Any]:
    """Build a portable JSON archive backup bundle."""
    items = _query_export_items(
        db,
        domain=domain,
        year_from=year_from,
        year_to=year_to,
        include_restricted=include_restricted,
        limit=limit,
    )
    chunks_by_item: dict[str, list[str]] = defaultdict(list)
    if include_chunks and items:
        ids = [it["id"] for it in items]
        with db.read() as conn:
            for i in range(0, len(ids), 400):
                batch = ids[i : i + 400]
                ph = ",".join("?" for _ in batch)
                for cr in conn.execute(
                    f"SELECT item_id, text FROM chunks WHERE item_id IN ({ph}) ORDER BY item_id, chunk_index ASC",
                    batch,
                ).fetchall():
                    if len(chunks_by_item[cr["item_id"]]) < 20:
                        chunks_by_item[cr["item_id"]].append(str(cr["text"]))

    stories = []
    for it in items:
        loc0 = it["locations"][0] if it["locations"] else None
        stories.append(
            {
                "lifescribe_id": it["id"],
                "title": it["title"],
                "domain": it["domain"],
                "content_type": it["content_type"],
                "source_platform": it["source_platform"],
                "privacy_label": it["privacy_label"],
                "event_date": it["primary_date"],
                "canonical_path": it["canonical_path"],
                "word_count": it["word_count"],
                "notes": it["user_notes"],
                "tags": [t["value"] for t in it["tags"] if t["tag_type"] != "person"],
                "people": [t["value"] for t in it["tags"] if t["tag_type"] == "person"],
                "location": (
                    {
                        "name": loc0.get("place_label"),
                        "city": loc0.get("city"),
                        "country": loc0.get("country"),
                        "latitude": loc0.get("latitude"),
                        "longitude": loc0.get("longitude"),
                    }
                    if loc0
                    else None
                ),
                "body": "\n\n".join(chunks_by_item.get(it["id"], [])) if include_chunks else "",
            }
        )

    return {
        "schema_version": "0.4.0",
        "exported_by": "LifeScribe Archive",
        "exported_at": utc_now_iso(),
        "total_items": len(stories),
        "items": stories,
    }
