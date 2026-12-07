"""Four deterministic read-only tools shared by Built-in Chat and the Local MCP Server."""

from __future__ import annotations

from typing import Any

from lifescribe.db.connection import Database
from lifescribe.db.repositories.analytics import AnalyticsRepository
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.search.hybrid import HybridSearchEngine

OPENAI_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_archive",
            "description": (
                "Search the user's personal archive using hybrid lexical (FTS5) + semantic search "
                "with optional structured filters (domain, content_type, dates, country, city, tag). "
                "Returns diversified source excerpts with item_id and locators for [S1] citations."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query text."},
                    "domain": {"type": "string", "description": "Optional Life Domain filter (e.g. Health, Finance, Websites, Media)."},
                    "content_type": {"type": "string", "description": "Optional content_type filter (e.g. document, blog_post, email, photo, video, transcript)."},
                    "date_from": {"type": "string", "description": "Optional start ISO date or year (e.g. '2018' or '2018-01-01')."},
                    "date_to": {"type": "string", "description": "Optional end ISO date or year (e.g. '2024' or '2024-12-31')."},
                    "country": {"type": "string", "description": "Optional country name filter."},
                    "city": {"type": "string", "description": "Optional city name filter."},
                    "tag": {"type": "string", "description": "Optional person, place, keyword, or category tag."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 8},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "filter_timeline_and_places",
            "description": (
                "Inspect dated archive items and geographic places/countries/cities across a time range "
                "without requiring a keyword query. Ideal for travel history, life chronology, or 'when/where' questions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "year_from": {"type": "integer", "description": "Start year (inclusive)."},
                    "year_to": {"type": "integer", "description": "End year (inclusive)."},
                    "country": {"type": "string", "description": "Optional country name."},
                    "city": {"type": "string", "description": "Optional city name."},
                    "domain": {"type": "string", "description": "Optional Life Domain."},
                    "tag": {"type": "string", "description": "Optional tag or person label."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_archive_stats",
            "description": (
                "Compute deterministic SQLite statistics and coverage summaries grouped by domain, content_type, "
                "year, country, health, or overview."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "group_by": {
                        "type": "string",
                        "enum": ["overview", "domain", "content_type", "year", "decade", "country", "health", "mentions"],
                        "description": "Aggregation dimension.",
                    },
                    "filters": {
                        "type": "object",
                        "properties": {
                            "domain": {"type": "string"},
                            "content_type": {"type": "string"},
                            "year_from": {"type": "integer"},
                            "year_to": {"type": "integer"},
                            "country": {"type": "string"},
                            "tag": {"type": "string"},
                        },
                    },
                },
                "required": ["group_by"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_item_details",
            "description": (
                "Fetch complete provenance, dates, locations, tags (including verified vs unverified status), "
                "manual notes, and optionally text/transcript chunks for a specific archive item_id."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string", "description": "Exact item_id from search_archive or filter_timeline_and_places."},
                    "include_chunks": {"type": "boolean", "default": True},
                },
                "required": ["item_id"],
            },
        },
    },
]


class ArchiveToolService:
    """Deterministic read-only archive tools shared identically by Built-in Chat and MCP."""

    def __init__(
        self,
        db: Database,
        hybrid_search: HybridSearchEngine,
        items_repo: ItemsRepository | None = None,
        analytics_repo: AnalyticsRepository | None = None,
    ) -> None:
        self.db = db
        self.hybrid = hybrid_search
        self.items = items_repo or ItemsRepository(db)
        self.analytics = analytics_repo or AnalyticsRepository(db)

    def search_archive(
        self,
        query: str,
        *,
        domain: str | None = None,
        content_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        country: str | None = None,
        city: str | None = None,
        tag: str | None = None,
        limit: int = 8,
    ) -> dict[str, Any]:
        capped = max(1, min(int(limit or 8), 25))
        return self.hybrid.search(
            query,
            domain=domain,
            content_type=content_type,
            date_from=date_from,
            date_to=date_to,
            country=country,
            city=city,
            tag=tag,
            limit=capped,
        )

    def filter_timeline_and_places(
        self,
        *,
        year_from: int | None = None,
        year_to: int | None = None,
        country: str | None = None,
        city: str | None = None,
        domain: str | None = None,
        tag: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        timeline = self.analytics.timeline(
            granularity="year",
            domain=domain,
            year_from=year_from,
            year_to=year_to,
            country=country,
            tag=tag,
        )
        geo = self.analytics.travel_map(
            domain=domain,
            year_from=year_from,
            year_to=year_to,
            country=country,
            tag=tag,
        )
        listing = self.items.search_items(
            domain=domain,
            country=country,
            city=city,
            year_from=year_from,
            year_to=year_to,
            tag=tag,
            sort="date_desc",
            limit=max(1, min(int(limit or 20), 40)),
        )
        compact_items = [
            {
                "item_id": it["id"],
                "title": it["title"],
                "domain": it["domain"],
                "content_type": it["content_type"],
                "primary_date": it["primary_date"],
                "primary_date_type": it["primary_date_type"],
                "places": it.get("places", []),
                "canonical_path": it["canonical_path"],
            }
            for it in listing["items"]
        ]
        return {
            "total_matching_items": listing["total"],
            "timeline_years": timeline["series"][:40],
            "countries": geo["countries"][:30],
            "cities": geo["cities"][:30],
            "items": compact_items,
            "epistemic_note": (
                "Event dates exclude filesystem mtime. Camera GPS and timeline coordinates indicate device location, "
                "not verified presence of a specific person."
            ),
        }

    def get_archive_stats(
        self,
        group_by: str = "overview",
        *,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        f = filters or {}
        common = {
            "domain": f.get("domain"),
            "content_type": f.get("content_type"),
            "year_from": f.get("year_from"),
            "year_to": f.get("year_to"),
            "country": f.get("country"),
            "tag": f.get("tag"),
        }
        if group_by == "overview":
            return self.analytics.overview(**common)
        if group_by in ("domain", "content_type"):
            dom = self.analytics.domains_breakdown(**common)
            return {
                "group_by": group_by,
                "rows": dom["domains"] if group_by == "domain" else dom["content_types"],
                "extensions": dom["extensions"][:10],
            }
        if group_by in ("year", "decade"):
            return self.analytics.timeline(granularity=group_by, **common)
        if group_by == "country":
            mp = self.analytics.travel_map(**common)
            return {
                "group_by": "country",
                "countries_count": mp["countries_count"],
                "cities_count": mp["cities_count"],
                "countries": mp["countries"],
                "cities": mp["cities"][:30],
            }
        if group_by == "health":
            hl = self.analytics.archive_health(**common)
            return {
                "group_by": "health",
                "kpis": hl["kpis"],
                "unsupported_by_ext": hl["unsupported_by_ext"],
            }
        if group_by == "mentions":
            return self.analytics.top_mentions(**common, limit=15)
        raise ValueError(f"Unsupported group_by dimension: {group_by}")

    def get_item_details(self, item_id: str, *, include_chunks: bool = True) -> dict[str, Any]:
        detail = self.items.get_detail(item_id)
        if not detail:
            return {"error": f"Item not found: {item_id}"}
        out = {
            "item_id": detail["id"],
            "title": detail["title"],
            "canonical_path": detail["canonical_path"],
            "domain": detail["domain"],
            "domain_source": detail["domain_source"],
            "content_type": detail["content_type"],
            "source_platform": detail["source_platform"],
            "availability": detail["availability"],
            "extraction_status": detail["extraction_status"],
            "warning": detail["warning"],
            "primary_date": detail["primary_date"],
            "primary_date_type": detail["primary_date_type"],
            "word_count": detail["word_count"],
            "duration_seconds": detail["duration_seconds"],
            "user_notes": detail["user_notes"],
            "dates": detail["dates"][:25],
            "locations": detail["locations"][:25],
            "tags": [
                {
                    "tag_type": t["tag_type"],
                    "value": t["value"],
                    "source": t["source"],
                    "verified": bool(t["verified"]),
                }
                for t in detail["tags"][:40]
            ],
        }
        if include_chunks:
            out["chunks"] = [
                {
                    "chunk_id": c["id"],
                    "locator": c["locator"],
                    "text": c["text"][:1500],
                    "start_time_sec": c["start_time_sec"],
                    "end_time_sec": c["end_time_sec"],
                }
                for c in detail["chunks"][:15]
            ]
        return out

    def dispatch(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Dispatch an LLM tool call safely to one of the 4 deterministic read-only tools."""
        args = arguments if isinstance(arguments, dict) else {}
        if tool_name == "search_archive":
            return self.search_archive(
                query=str(args.get("query", "")),
                domain=args.get("domain"),
                content_type=args.get("content_type"),
                date_from=args.get("date_from"),
                date_to=args.get("date_to"),
                country=args.get("country"),
                city=args.get("city"),
                tag=args.get("tag"),
                limit=int(args.get("limit") or 8),
            )
        if tool_name == "filter_timeline_and_places":
            return self.filter_timeline_and_places(
                year_from=args.get("year_from"),
                year_to=args.get("year_to"),
                country=args.get("country"),
                city=args.get("city"),
                domain=args.get("domain"),
                tag=args.get("tag"),
            )
        if tool_name == "get_archive_stats":
            return self.get_archive_stats(
                group_by=str(args.get("group_by") or "overview"),
                filters=args.get("filters") if isinstance(args.get("filters"), dict) else None,
            )
        if tool_name == "get_item_details":
            return self.get_item_details(
                item_id=str(args.get("item_id", "")),
                include_chunks=bool(args.get("include_chunks", True)),
            )
        raise ValueError(f"Unknown archive tool: {tool_name}")
