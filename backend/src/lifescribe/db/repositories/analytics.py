"""LLM-free SQLite analytics aggregations for all five Phase 2 visualizations."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import normalize_tag

# Stopwords for recurring document title/term trend extraction (zero-AI)
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "have", "your", "about", "into",
        "over", "under", "after", "before", "between", "through", "during", "without", "within",
        "file", "files", "document", "documents", "page", "pages", "copy", "final", "draft",
        "new", "old", "img", "dsc", "pxl", "mov", "mp4", "jpg", "jpeg", "png", "pdf", "docx",
        "xlsx", "txt", "xml", "json", "html", "export", "backup", "archive", "data", "notes",
        "note", "item", "untitled", "unnamed", "photo", "video", "image", "scan", "scanned",
        "report", "summary", "list", "info", "more", "some", "other", "all", "are", "was",
        "were", "been", "being", "will", "would", "could", "should", "can", "not", "but",
        "you", "our", "out", "one", "two", "how", "what", "when", "where", "who", "why",
    }
)

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z'-]{2,}")

# Timeline stacked buckets mapping content_type -> friendly series key
TIMELINE_BUCKETS = (
    "documents",
    "blog_posts",
    "communications",
    "transcripts",
    "photos_videos",
    "other",
)


def _timeline_bucket(content_type: str) -> str:
    if content_type in ("document", "spreadsheet", "presentation", "note", "health_record", "financial_record", "genealogy"):
        return "documents"
    if content_type in ("blog_post", "web_archive", "bookmark", "social_post"):
        return "blog_posts"
    if content_type in ("email", "chat_log", "sms_log"):
        return "communications"
    if content_type == "transcript":
        return "transcripts"
    if content_type in ("photo", "video", "audio", "location_history"):
        return "photos_videos"
    return "other"


def _build_global_where(
    *,
    alias: str = "i",
    domain: str | None = None,
    content_type: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    country: str | None = None,
    tag: str | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if domain:
        clauses.append(f"{alias}.domain = ?")
        params.append(domain)
    if content_type:
        clauses.append(f"{alias}.content_type = ?")
        params.append(content_type)
    if year_from is not None:
        clauses.append(
            f"""(
                ({alias}.primary_date IS NOT NULL AND CAST(substr({alias}.primary_date, 1, 4) AS INTEGER) >= ?)
                OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = {alias}.id AND d.date_year >= ?)
            )"""
        )
        params.extend([year_from, year_from])
    if year_to is not None:
        clauses.append(
            f"""(
                ({alias}.primary_date IS NOT NULL AND CAST(substr({alias}.primary_date, 1, 4) AS INTEGER) <= ?)
                OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = {alias}.id AND d.date_year <= ?)
            )"""
        )
        params.extend([year_to, year_to])
    if country:
        clauses.append(
            f"EXISTS (SELECT 1 FROM item_locations l WHERE l.item_id = {alias}.id AND lower(l.country) = lower(?))"
        )
        params.append(country)
    if tag:
        clauses.append(
            f"EXISTS (SELECT 1 FROM item_tags t WHERE t.item_id = {alias}.id AND t.normalized_value = ?)"
        )
        params.append(normalize_tag(tag))

    sql = (" AND ".join(clauses)) if clauses else "1=1"
    return sql, params


class AnalyticsRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def overview(
        self,
        *,
        domain: str | None = None,
        content_type: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        where_sql, params = _build_global_where(
            domain=domain,
            content_type=content_type,
            year_from=year_from,
            year_to=year_to,
            country=country,
            tag=tag,
        )
        with self.db.read() as conn:
            row = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_items,
                    COALESCE(SUM(i.word_count), 0) AS total_words,
                    COALESCE(SUM(i.file_size), 0) AS total_bytes,
                    SUM(CASE WHEN i.primary_date IS NOT NULL THEN 1 ELSE 0 END) AS dated_items,
                    MIN(CASE WHEN i.primary_date IS NOT NULL THEN CAST(substr(i.primary_date, 1, 4) AS INTEGER) END) AS min_year,
                    MAX(CASE WHEN i.primary_date IS NOT NULL THEN CAST(substr(i.primary_date, 1, 4) AS INTEGER) END) AS max_year,
                    SUM(CASE WHEN i.availability IN ('missing', 'offline') THEN 1 ELSE 0 END) AS missing_offline_count,
                    SUM(CASE WHEN i.extraction_status = 'unsupported' THEN 1 ELSE 0 END) AS unsupported_count,
                    SUM(CASE WHEN i.domain IN ('Unclassified', 'Misc') THEN 1 ELSE 0 END) AS unclassified_count
                FROM items i
                WHERE {where_sql}
                """,
                params,
            ).fetchone()

            sources_count = int(conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0])

            geo_row = conn.execute(
                f"""
                SELECT
                    COUNT(DISTINCT CASE WHEN l.country IS NOT NULL AND l.country != '' THEN l.country END) AS countries_count,
                    COUNT(DISTINCT CASE WHEN l.city IS NOT NULL AND l.city != '' THEN l.city || ',' || COALESCE(l.country, '') END) AS cities_count,
                    COUNT(DISTINCT l.item_id) AS geotagged_items
                FROM item_locations l
                JOIN items i ON i.id = l.item_id
                WHERE {where_sql}
                """,
                params,
            ).fetchone()

            dup_row = conn.execute(
                f"""
                SELECT COUNT(*) AS dup_groups, COALESCE(SUM(extra_count), 0) AS duplicate_files
                FROM (
                    SELECT content_hash, COUNT(*) - 1 AS extra_count
                    FROM items i
                    WHERE i.parent_item_id IS NULL AND i.file_size > 0 AND {where_sql}
                    GROUP BY content_hash
                    HAVING COUNT(*) > 1
                )
                """,
                params,
            ).fetchone()

            top_domains = [
                {"domain": r["domain"], "count": int(r["cnt"]), "words": int(r["words"])}
                for r in conn.execute(
                    f"""
                    SELECT i.domain, COUNT(*) AS cnt, COALESCE(SUM(i.word_count), 0) AS words
                    FROM items i
                    WHERE {where_sql}
                    GROUP BY i.domain
                    ORDER BY cnt DESC, i.domain ASC
                    LIMIT 8
                    """,
                    params,
                ).fetchall()
            ]

            top_countries = [
                {"country": r["country"], "count": int(r["cnt"])}
                for r in conn.execute(
                    f"""
                    SELECT l.country, COUNT(DISTINCT l.item_id) AS cnt
                    FROM item_locations l
                    JOIN items i ON i.id = l.item_id
                    WHERE l.country IS NOT NULL AND l.country != '' AND {where_sql}
                    GROUP BY l.country
                    ORDER BY cnt DESC, l.country ASC
                    LIMIT 8
                    """,
                    params,
                ).fetchall()
            ]

            top_people = [
                {"value": r["label"], "count": int(r["cnt"])}
                for r in conn.execute(
                    f"""
                    SELECT MIN(t.value) AS label, COUNT(DISTINCT t.item_id) AS cnt
                    FROM item_tags t
                    JOIN items i ON i.id = t.item_id
                    WHERE t.tag_type = 'person' AND {where_sql}
                    GROUP BY t.normalized_value
                    ORDER BY cnt DESC, label ASC
                    LIMIT 8
                    """,
                    params,
                ).fetchall()
            ]

            year_spark = [
                {"year": int(r["yr"]), "count": int(r["cnt"])}
                for r in conn.execute(
                    f"""
                    SELECT CAST(substr(i.primary_date, 1, 4) AS INTEGER) AS yr, COUNT(*) AS cnt
                    FROM items i
                    WHERE i.primary_date IS NOT NULL
                      AND length(i.primary_date) >= 4
                      AND CAST(substr(i.primary_date, 1, 4) AS INTEGER) BETWEEN 1900 AND 2100
                      AND {where_sql}
                    GROUP BY yr
                    ORDER BY yr ASC
                    """,
                    params,
                ).fetchall()
            ]

        return {
            "kpis": {
                "total_items": int(row["total_items"] or 0),
                "total_words": int(row["total_words"] or 0),
                "total_bytes": int(row["total_bytes"] or 0),
                "dated_items": int(row["dated_items"] or 0),
                "min_year": int(row["min_year"]) if row["min_year"] is not None else None,
                "max_year": int(row["max_year"]) if row["max_year"] is not None else None,
                "sources_count": sources_count,
                "countries_count": int(geo_row["countries_count"] or 0),
                "cities_count": int(geo_row["cities_count"] or 0),
                "geotagged_items": int(geo_row["geotagged_items"] or 0),
                "duplicate_groups": int(dup_row["dup_groups"] or 0),
                "duplicate_files": int(dup_row["duplicate_files"] or 0),
                "missing_offline_count": int(row["missing_offline_count"] or 0),
                "unsupported_count": int(row["unsupported_count"] or 0),
                "unclassified_count": int(row["unclassified_count"] or 0),
            },
            "top_domains": top_domains,
            "top_countries": top_countries,
            "top_people": top_people,
            "timeline_sparkline": year_spark,
        }

    def timeline(
        self,
        *,
        granularity: str = "year",
        domain: str | None = None,
        content_type: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        """Viz 1: Life Timeline & Activity grouped by decade, year, or month."""
        where_sql, params = _build_global_where(
            domain=domain,
            content_type=content_type,
            year_from=year_from,
            year_to=year_to,
            country=country,
            tag=tag,
        )
        with self.db.read() as conn:
            rows = conn.execute(
                f"""
                SELECT i.primary_date, i.content_type
                FROM items i
                WHERE {where_sql}
                """,
                params,
            ).fetchall()

        buckets: dict[str, dict[str, Any]] = {}
        undated_count = 0
        dated_count = 0

        for r in rows:
            pdate = r["primary_date"]
            ctype = r["content_type"] or "other"
            if not pdate or len(pdate) < 4 or not pdate[:4].isdigit():
                undated_count += 1
                continue
            yr = int(pdate[:4])
            if yr < 1800 or yr > 2100:
                undated_count += 1
                continue

            dated_count += 1
            if granularity == "decade":
                dec = (yr // 10) * 10
                period = f"{dec}s"
                y_start, y_end = dec, dec + 9
            elif granularity == "month":
                mo = pdate[5:7] if len(pdate) >= 7 and pdate[5:7].isdigit() else "01"
                period = f"{yr}-{mo}"
                y_start, y_end = yr, yr
            else:
                period = str(yr)
                y_start, y_end = yr, yr

            entry = buckets.get(period)
            if entry is None:
                entry = {
                    "period": period,
                    "year_from": y_start,
                    "year_to": y_end,
                    "total": 0,
                    **{b: 0 for b in TIMELINE_BUCKETS},
                }
                buckets[period] = entry
            bkey = _timeline_bucket(ctype)
            entry[bkey] += 1
            entry["total"] += 1

        series = [buckets[k] for k in sorted(buckets.keys())]
        return {
            "granularity": granularity,
            "dated_items": dated_count,
            "undated_items": undated_count,
            "series": series,
        }

    def travel_map(
        self,
        *,
        domain: str | None = None,
        content_type: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        """Viz 2: Clustered geographic pins + country/city summary tables + year range bounds."""
        # Year bounds across ALL geolocated items (unfiltered by year slider so the slider stays usable)
        base_where, base_params = _build_global_where(
            domain=domain,
            content_type=content_type,
            country=country,
            tag=tag,
        )
        with self.db.read() as conn:
            bound_row = conn.execute(
                f"""
                SELECT
                    MIN(CAST(substr(COALESCE(l.visited_at, i.primary_date), 1, 4) AS INTEGER)) AS min_yr,
                    MAX(CAST(substr(COALESCE(l.visited_at, i.primary_date), 1, 4) AS INTEGER)) AS max_yr
                FROM item_locations l
                JOIN items i ON i.id = l.item_id
                WHERE COALESCE(l.visited_at, i.primary_date) IS NOT NULL
                  AND length(COALESCE(l.visited_at, i.primary_date)) >= 4
                  AND {base_where}
                """,
                base_params,
            ).fetchone()

            # Use base_where (without item-level year bounds) so multi-year location histories
            # (e.g. Google Timeline) are filtered accurately per-point by visited_at below.
            loc_rows = conn.execute(
                f"""
                SELECT l.item_id, l.latitude, l.longitude, l.country, l.region, l.city,
                       l.place_label, l.visited_at, l.source, l.verified,
                       i.title, i.primary_date, i.content_type
                FROM item_locations l
                JOIN items i ON i.id = l.item_id
                WHERE {base_where}
                """,
                base_params,
            ).fetchall()

        # Filter location points by visited_at year if year_from/year_to specified (for multi-year Google Timeline files!)
        clusters: dict[tuple[Any, ...], dict[str, Any]] = {}
        country_items: dict[str, set[str]] = defaultdict(set)
        country_points: Counter[str] = Counter()
        country_years: dict[str, set[int]] = defaultdict(set)
        city_items: dict[tuple[str, str, str], set[str]] = defaultdict(set)
        city_coords: dict[tuple[str, str, str], tuple[float, float]] = {}
        total_points = 0
        distinct_items: set[str] = set()

        for r in loc_rows:
            dt_str = r["visited_at"] or r["primary_date"]
            yr: int | None = None
            if dt_str and len(dt_str) >= 4 and dt_str[:4].isdigit():
                yr_val = int(dt_str[:4])
                if 1800 <= yr_val <= 2100:
                    yr = yr_val

            if (year_from is not None or year_to is not None) and yr is None:
                continue
            if year_from is not None and yr is not None and yr < year_from:
                continue
            if year_to is not None and yr is not None and yr > year_to:
                continue

            total_points += 1
            distinct_items.add(r["item_id"])

            c_name = (r["country"] or "").strip()
            city_name = (r["city"] or "").strip()
            reg_name = (r["region"] or "").strip()
            if c_name:
                country_items[c_name].add(r["item_id"])
                country_points[c_name] += 1
                if yr is not None:
                    country_years[c_name].add(yr)
            if city_name:
                ck = (city_name, reg_name, c_name)
                city_items[ck].add(r["item_id"])
                if r["latitude"] is not None and r["longitude"] is not None and ck not in city_coords:
                    city_coords[ck] = (float(r["latitude"]), float(r["longitude"]))

            if r["latitude"] is not None and r["longitude"] is not None:
                lat = float(r["latitude"])
                lon = float(r["longitude"])
                # Cluster within ~10km grid cell (0.1 deg) or exact city+country
                cluster_key = (city_name or round(lat, 1), c_name or round(lon, 1))
                cl = clusters.get(cluster_key)
                if cl is None:
                    label = (
                        ", ".join(filter(None, [city_name, reg_name if c_name == "United States of America" else "", c_name]))
                        or r["place_label"]
                        or f"{lat:.2f}, {lon:.2f}"
                    )
                    cl = {
                        "id": f"{cluster_key[0]}:{cluster_key[1]}",
                        "latitude_sum": 0.0,
                        "longitude_sum": 0.0,
                        "point_count": 0,
                        "item_ids": set(),
                        "country": c_name or None,
                        "region": reg_name or None,
                        "city": city_name or None,
                        "label": label,
                        "sources": set(),
                        "years": set(),
                        "sample_titles": [],
                    }
                    clusters[cluster_key] = cl
                cl["latitude_sum"] += lat
                cl["longitude_sum"] += lon
                cl["point_count"] += 1
                cl["item_ids"].add(r["item_id"])
                cl["sources"].add(r["source"])
                if yr is not None:
                    cl["years"].add(yr)
                if len(cl["sample_titles"]) < 4 and r["title"] not in cl["sample_titles"]:
                    cl["sample_titles"].append(r["title"])

        pins = []
        for cl in clusters.values():
            cnt = cl["point_count"]
            yrs = sorted(cl["years"])
            pins.append(
                {
                    "id": cl["id"],
                    "latitude": round(cl["latitude_sum"] / cnt, 5),
                    "longitude": round(cl["longitude_sum"] / cnt, 5),
                    "point_count": cnt,
                    "item_count": len(cl["item_ids"]),
                    "country": cl["country"],
                    "region": cl["region"],
                    "city": cl["city"],
                    "label": cl["label"],
                    "sources": sorted(cl["sources"]),
                    "min_year": yrs[0] if yrs else None,
                    "max_year": yrs[-1] if yrs else None,
                    "sample_titles": cl["sample_titles"],
                }
            )
        pins.sort(key=lambda p: (-p["point_count"], p["label"]))

        countries = [
            {
                "country": c,
                "item_count": len(ids),
                "point_count": country_points[c],
                "min_year": min(country_years[c]) if country_years[c] else None,
                "max_year": max(country_years[c]) if country_years[c] else None,
            }
            for c, ids in country_items.items()
        ]
        countries.sort(key=lambda x: (-x["item_count"], -x["point_count"], x["country"]))

        cities = [
            {
                "city": ck[0],
                "region": ck[1] or None,
                "country": ck[2] or None,
                "item_count": len(ids),
                "latitude": round(city_coords[ck][0], 5) if ck in city_coords else None,
                "longitude": round(city_coords[ck][1], 5) if ck in city_coords else None,
            }
            for ck, ids in city_items.items()
        ]
        cities.sort(key=lambda x: (-x["item_count"], x["city"]))

        min_b = int(bound_row["min_yr"]) if bound_row and bound_row["min_yr"] is not None else None
        max_b = int(bound_row["max_yr"]) if bound_row and bound_row["max_yr"] is not None else None

        return {
            "total_points": total_points,
            "geotagged_items": len(distinct_items),
            "countries_count": len(countries),
            "cities_count": len(cities),
            "year_bounds": {"min_year": min_b, "max_year": max_b},
            "pins": pins[:1000],
            "countries": countries,
            "cities": cities[:100],
        }

    def domains_breakdown(
        self,
        *,
        domain: str | None = None,
        content_type: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        """Viz 3: Life Domains, content types, extensions, word counts, disk footprint, and domain-over-time series."""
        where_sql, params = _build_global_where(
            domain=domain,
            content_type=content_type,
            year_from=year_from,
            year_to=year_to,
            country=country,
            tag=tag,
        )
        with self.db.read() as conn:
            domains = [
                {
                    "domain": r["domain"],
                    "item_count": int(r["item_count"]),
                    "word_count": int(r["word_count"]),
                    "total_bytes": int(r["total_bytes"]),
                    "dated_count": int(r["dated_count"]),
                }
                for r in conn.execute(
                    f"""
                    SELECT i.domain,
                           COUNT(*) AS item_count,
                           COALESCE(SUM(i.word_count), 0) AS word_count,
                           COALESCE(SUM(i.file_size), 0) AS total_bytes,
                           SUM(CASE WHEN i.primary_date IS NOT NULL THEN 1 ELSE 0 END) AS dated_count
                    FROM items i
                    WHERE {where_sql}
                    GROUP BY i.domain
                    ORDER BY item_count DESC, i.domain ASC
                    """,
                    params,
                ).fetchall()
            ]

            content_types = [
                {
                    "content_type": r["content_type"],
                    "item_count": int(r["item_count"]),
                    "word_count": int(r["word_count"]),
                    "total_bytes": int(r["total_bytes"]),
                }
                for r in conn.execute(
                    f"""
                    SELECT i.content_type,
                           COUNT(*) AS item_count,
                           COALESCE(SUM(i.word_count), 0) AS word_count,
                           COALESCE(SUM(i.file_size), 0) AS total_bytes
                    FROM items i
                    WHERE {where_sql}
                    GROUP BY i.content_type
                    ORDER BY item_count DESC, i.content_type ASC
                    """,
                    params,
                ).fetchall()
            ]

            extensions = [
                {
                    "extension": r["extension"] or "(none)",
                    "item_count": int(r["item_count"]),
                    "total_bytes": int(r["total_bytes"]),
                }
                for r in conn.execute(
                    f"""
                    SELECT i.extension,
                           COUNT(*) AS item_count,
                           COALESCE(SUM(i.file_size), 0) AS total_bytes
                    FROM items i
                    WHERE i.parent_item_id IS NULL AND {where_sql}
                    GROUP BY i.extension
                    ORDER BY item_count DESC, i.extension ASC
                    LIMIT 20
                    """,
                    params,
                ).fetchall()
            ]

            # Top 7 domains stacked by year
            top_domain_names = [d["domain"] for d in domains[:7]]
            yr_rows = conn.execute(
                f"""
                SELECT CAST(substr(i.primary_date, 1, 4) AS INTEGER) AS yr,
                       i.domain,
                       COUNT(*) AS cnt
                FROM items i
                WHERE i.primary_date IS NOT NULL
                  AND length(i.primary_date) >= 4
                  AND CAST(substr(i.primary_date, 1, 4) AS INTEGER) BETWEEN 1800 AND 2100
                  AND {where_sql}
                GROUP BY yr, i.domain
                ORDER BY yr ASC
                """,
                params,
            ).fetchall()

        by_year: dict[int, dict[str, Any]] = {}
        for r in yr_rows:
            yr = int(r["yr"])
            dom = r["domain"]
            bucket = dom if dom in top_domain_names else "Other"
            row_dict = by_year.setdefault(yr, {"year": yr, **{d: 0 for d in top_domain_names}, "Other": 0})
            row_dict[bucket] += int(r["cnt"])

        series_keys = list(top_domain_names)
        if any(v.get("Other", 0) > 0 for v in by_year.values()):
            series_keys.append("Other")

        return {
            "domains": domains,
            "content_types": content_types,
            "extensions": extensions,
            "domain_series_keys": series_keys,
            "domains_over_time": [by_year[y] for y in sorted(by_year.keys())],
        }

    def archive_health(
        self,
        *,
        domain: str | None = None,
        content_type: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        """Viz 4: Actionable Archive Health & Coverage KPIs and drill-down lists."""
        where_sql, params = _build_global_where(
            domain=domain,
            content_type=content_type,
            year_from=year_from,
            year_to=year_to,
            country=country,
            tag=tag,
        )
        with self.db.read() as conn:
            summary_row = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_items,
                    SUM(CASE WHEN i.availability = 'missing' THEN 1 ELSE 0 END) AS missing_count,
                    SUM(CASE WHEN i.availability = 'offline' THEN 1 ELSE 0 END) AS offline_count,
                    SUM(CASE WHEN i.extraction_status = 'unsupported' THEN 1 ELSE 0 END) AS unsupported_count,
                    SUM(CASE WHEN i.extraction_status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                    SUM(CASE WHEN i.extension = '.pdf' AND (i.metadata_json LIKE '%"needs_ocr": true%' OR i.extraction_status = 'metadata_only') THEN 1 ELSE 0 END) AS pdfs_needing_ocr_count,
                    SUM(CASE WHEN i.domain IN ('Unclassified', 'Misc') THEN 1 ELSE 0 END) AS unclassified_count,
                    SUM(CASE WHEN i.primary_date IS NULL THEN 1 ELSE 0 END) AS missing_date_count,
                    SUM(CASE WHEN i.content_type IN ('photo', 'video') AND NOT EXISTS (SELECT 1 FROM item_locations l WHERE l.item_id = i.id) THEN 1 ELSE 0 END) AS media_missing_gps_count
                FROM items i
                WHERE {where_sql}
                """,
                params,
            ).fetchone()

            # Duplicate content hashes (top-level non-empty files)
            dup_hashes = conn.execute(
                f"""
                SELECT i.content_hash, COUNT(*) AS copy_count, MAX(i.file_size) AS unit_size
                FROM items i
                WHERE i.parent_item_id IS NULL AND i.file_size > 0 AND {where_sql}
                GROUP BY i.content_hash
                HAVING COUNT(*) > 1
                ORDER BY (COUNT(*) - 1) * MAX(i.file_size) DESC, copy_count DESC
                LIMIT 100
                """,
                params,
            ).fetchall()

            duplicate_groups: list[dict[str, Any]] = []
            total_dup_files = 0
            reclaimable_bytes = 0
            for dh in dup_hashes:
                copies = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT i.id, i.title, i.canonical_path, i.domain, i.file_size, i.availability, s.name AS source_name
                        FROM items i
                        JOIN sources s ON s.id = i.source_id
                        WHERE i.content_hash = ? AND i.parent_item_id IS NULL
                        ORDER BY i.canonical_path ASC
                        """,
                        (dh["content_hash"],),
                    ).fetchall()
                ]
                extra = int(dh["copy_count"]) - 1
                total_dup_files += extra
                reclaimable_bytes += extra * int(dh["unit_size"] or 0)
                duplicate_groups.append(
                    {
                        "content_hash": dh["content_hash"],
                        "copy_count": int(dh["copy_count"]),
                        "file_size": int(dh["unit_size"] or 0),
                        "reclaimable_bytes": extra * int(dh["unit_size"] or 0),
                        "items": copies,
                    }
                )

            missing_offline_items = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id, i.title, i.canonical_path, i.domain, i.availability, i.file_size,
                           i.updated_at, s.name AS source_name, s.id AS source_id
                    FROM items i
                    JOIN sources s ON s.id = i.source_id
                    WHERE i.availability IN ('missing', 'offline') AND {where_sql}
                    ORDER BY i.updated_at DESC
                    LIMIT 100
                    """,
                    params,
                ).fetchall()
            ]

            unsupported_by_ext = [
                {
                    "extension": r["extension"] or "(no ext)",
                    "count": int(r["cnt"]),
                    "total_bytes": int(r["total_bytes"]),
                    "sample_warning": r["sample_warning"],
                }
                for r in conn.execute(
                    f"""
                    SELECT i.extension,
                           COUNT(*) AS cnt,
                           COALESCE(SUM(i.file_size), 0) AS total_bytes,
                           MAX(i.warning) AS sample_warning
                    FROM items i
                    WHERE i.extraction_status = 'unsupported' AND {where_sql}
                    GROUP BY i.extension
                    ORDER BY cnt DESC
                    """,
                    params,
                ).fetchall()
            ]

            pdfs_needing_ocr = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id, i.title, i.canonical_path, i.domain, i.file_size, i.warning
                    FROM items i
                    WHERE i.extension = '.pdf'
                      AND (i.metadata_json LIKE '%"needs_ocr": true%' OR i.extraction_status = 'metadata_only')
                      AND {where_sql}
                    ORDER BY i.file_size DESC
                    LIMIT 100
                    """,
                    params,
                ).fetchall()
            ]

            unclassified_items = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id, i.title, i.canonical_path, i.domain, i.content_type, i.extension, i.file_size
                    FROM items i
                    WHERE i.domain IN ('Unclassified', 'Misc') AND {where_sql}
                    ORDER BY i.updated_at DESC
                    LIMIT 100
                    """,
                    params,
                ).fetchall()
            ]

        total_items = int(summary_row["total_items"] or 0)
        dated_pct = (
            round(100.0 * (total_items - int(summary_row["missing_date_count"] or 0)) / total_items, 1)
            if total_items
            else 0.0
        )

        return {
            "kpis": {
                "total_items": total_items,
                "duplicate_groups": len(duplicate_groups),
                "duplicate_extra_files": total_dup_files,
                "reclaimable_bytes": reclaimable_bytes,
                "missing_count": int(summary_row["missing_count"] or 0),
                "offline_count": int(summary_row["offline_count"] or 0),
                "unsupported_count": int(summary_row["unsupported_count"] or 0),
                "failed_count": int(summary_row["failed_count"] or 0),
                "pdfs_needing_ocr_count": int(summary_row["pdfs_needing_ocr_count"] or 0),
                "unclassified_count": int(summary_row["unclassified_count"] or 0),
                "missing_date_count": int(summary_row["missing_date_count"] or 0),
                "dated_coverage_pct": dated_pct,
                "media_missing_gps_count": int(summary_row["media_missing_gps_count"] or 0),
            },
            "duplicate_groups": duplicate_groups,
            "missing_offline_items": missing_offline_items,
            "unsupported_by_ext": unsupported_by_ext,
            "pdfs_needing_ocr": pdfs_needing_ocr,
            "unclassified_items": unclassified_items,
        }

    def top_mentions(
        self,
        *,
        domain: str | None = None,
        content_type: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        tag: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Viz 5: LLM-free frequency rankings & yearly sparklines for people, places, keywords, and recurring terms."""
        where_sql, params = _build_global_where(
            domain=domain,
            content_type=content_type,
            year_from=year_from,
            year_to=year_to,
            country=country,
            tag=tag,
        )

        with self.db.read() as conn:
            tag_rows = conn.execute(
                f"""
                SELECT t.tag_type, t.value, t.normalized_value, t.verified, t.source,
                       i.id AS item_id, i.primary_date
                FROM item_tags t
                JOIN items i ON i.id = t.item_id
                WHERE {where_sql}
                """,
                params,
            ).fetchall()

            loc_rows = conn.execute(
                f"""
                SELECT l.country, l.city, l.place_label, l.visited_at,
                       i.id AS item_id, i.primary_date
                FROM item_locations l
                JOIN items i ON i.id = l.item_id
                WHERE {where_sql}
                """,
                params,
            ).fetchall()

            title_rows = conn.execute(
                f"""
                SELECT i.id, i.title, i.primary_date
                FROM items i
                WHERE {where_sql}
                LIMIT 10000
                """,
                params,
            ).fetchall()

        def _extract_year(dt_val: str | None) -> int | None:
            if dt_val and len(dt_val) >= 4 and dt_val[:4].isdigit():
                y = int(dt_val[:4])
                if 1800 <= y <= 2100:
                    return y
            return None

        # Aggregate people and keywords/categories/topics with yearly sparklines
        people_map: dict[str, dict[str, Any]] = {}
        keyword_map: dict[str, dict[str, Any]] = {}

        for r in tag_rows:
            ttype = r["tag_type"]
            norm = r["normalized_value"]
            target = people_map if ttype == "person" else (keyword_map if ttype in ("keyword", "topic", "category") else None)
            if target is None:
                continue
            entry = target.get(norm)
            if entry is None:
                entry = {
                    "value": r["value"],
                    "tag_type": ttype,
                    "item_ids": set(),
                    "verified": False,
                    "sources": set(),
                    "by_year": defaultdict(set),
                }
                target[norm] = entry
            entry["item_ids"].add(r["item_id"])
            if r["verified"]:
                entry["verified"] = True
            entry["sources"].add(r["source"])
            yr = _extract_year(r["primary_date"])
            if yr is not None:
                entry["by_year"][yr].add(r["item_id"])

        # Places (combined from item_locations city/country + manual place tags)
        places_map: dict[str, dict[str, Any]] = {}
        for r in loc_rows:
            label = ", ".join(filter(None, [r["city"], r["country"]])) or (r["country"] or r["place_label"] or "")
            label = label.strip()
            if not label:
                continue
            key = label.lower()
            entry = places_map.get(key)
            if entry is None:
                entry = {
                    "value": label,
                    "country": r["country"],
                    "city": r["city"],
                    "item_ids": set(),
                    "by_year": defaultdict(set),
                }
                places_map[key] = entry
            entry["item_ids"].add(r["item_id"])
            yr = _extract_year(r["visited_at"] or r["primary_date"])
            if yr is not None:
                entry["by_year"][yr].add(r["item_id"])

        for r in tag_rows:
            if r["tag_type"] != "place":
                continue
            key = r["normalized_value"]
            entry = places_map.get(key)
            if entry is None:
                entry = {
                    "value": r["value"],
                    "country": None,
                    "city": None,
                    "item_ids": set(),
                    "by_year": defaultdict(set),
                }
                places_map[key] = entry
            entry["item_ids"].add(r["item_id"])
            yr = _extract_year(r["primary_date"])
            if yr is not None:
                entry["by_year"][yr].add(r["item_id"])

        # Recurring document terms (titles) with yearly trends
        term_map: dict[str, dict[str, Any]] = {}
        for r in title_rows:
            tokens = {t.lower() for t in _TOKEN_RE.findall(r["title"] or "") if t.lower() not in _STOPWORDS and len(t) >= 3}
            yr = _extract_year(r["primary_date"])
            for tok in tokens:
                entry = term_map.get(tok)
                if entry is None:
                    entry = {"value": tok, "item_ids": set(), "by_year": defaultdict(set)}
                    term_map[tok] = entry
                entry["item_ids"].add(r["id"])
                if yr is not None:
                    entry["by_year"][yr].add(r["id"])

        def _finalize(
            mapping: dict[str, dict[str, Any]],
            *,
            min_count: int = 1,
            extra_fields: tuple[str, ...] = (),
        ) -> list[dict[str, Any]]:
            rows_out = []
            for entry in mapping.values():
                cnt = len(entry["item_ids"])
                if cnt < min_count:
                    continue
                trend = [{"year": y, "count": len(ids)} for y, ids in sorted(entry["by_year"].items())]
                item: dict[str, Any] = {
                    "value": entry["value"],
                    "item_count": cnt,
                    "yearly_trend": trend,
                }
                for f in extra_fields:
                    val = entry.get(f)
                    item[f] = sorted(val) if isinstance(val, set) else val
                rows_out.append(item)
            rows_out.sort(key=lambda x: (-x["item_count"], x["value"].lower()))
            return rows_out[:limit]

        return {
            "people": _finalize(people_map, extra_fields=("tag_type", "verified", "sources")),
            "places": _finalize(places_map, extra_fields=("country", "city")),
            "keywords": _finalize(keyword_map, extra_fields=("tag_type", "sources")),
            "recurring_terms": _finalize(term_map, min_count=2),
        }
