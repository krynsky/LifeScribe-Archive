"""FastAPI analytics router serving all five automatic (LLM-free) visualizations and offline GeoJSON."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from lifescribe.extractors.geo import COUNTRIES_GEOJSON

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/overview")
def analytics_overview(
    request: Request,
    domain: str | None = None,
    content_type: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    country: str | None = None,
    tag: str | None = None,
) -> dict[str, Any]:
    return request.app.state.runtime.analytics.overview(
        domain=domain,
        content_type=content_type,
        year_from=year_from,
        year_to=year_to,
        country=country,
        tag=tag,
    )


@router.get("/timeline")
def analytics_timeline(
    request: Request,
    granularity: str = Query("year", pattern="^(decade|year|month)$"),
    domain: str | None = None,
    content_type: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    country: str | None = None,
    tag: str | None = None,
) -> dict[str, Any]:
    return request.app.state.runtime.analytics.timeline(
        granularity=granularity,
        domain=domain,
        content_type=content_type,
        year_from=year_from,
        year_to=year_to,
        country=country,
        tag=tag,
    )


@router.get("/map")
def analytics_map(
    request: Request,
    domain: str | None = None,
    content_type: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    country: str | None = None,
    tag: str | None = None,
) -> dict[str, Any]:
    return request.app.state.runtime.analytics.travel_map(
        domain=domain,
        content_type=content_type,
        year_from=year_from,
        year_to=year_to,
        country=country,
        tag=tag,
    )


@router.get("/world-geojson")
def analytics_world_geojson() -> FileResponse:
    """Serve bundled Natural Earth 1:50m country polygons locally for 100% offline map rendering."""
    if not COUNTRIES_GEOJSON.is_file():
        raise HTTPException(status_code=404, detail="Offline Natural Earth countries GeoJSON not found.")
    return FileResponse(COUNTRIES_GEOJSON, media_type="application/geo+json")


@router.get("/domains")
def analytics_domains(
    request: Request,
    domain: str | None = None,
    content_type: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    country: str | None = None,
    tag: str | None = None,
) -> dict[str, Any]:
    return request.app.state.runtime.analytics.domains_breakdown(
        domain=domain,
        content_type=content_type,
        year_from=year_from,
        year_to=year_to,
        country=country,
        tag=tag,
    )


@router.get("/health")
def analytics_health(
    request: Request,
    domain: str | None = None,
    content_type: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    country: str | None = None,
    tag: str | None = None,
) -> dict[str, Any]:
    return request.app.state.runtime.analytics.archive_health(
        domain=domain,
        content_type=content_type,
        year_from=year_from,
        year_to=year_to,
        country=country,
        tag=tag,
    )


@router.get("/mentions")
def analytics_mentions(
    request: Request,
    domain: str | None = None,
    content_type: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    country: str | None = None,
    tag: str | None = None,
    limit: int = Query(25, ge=1, le=100),
) -> dict[str, Any]:
    return request.app.state.runtime.analytics.top_mentions(
        domain=domain,
        content_type=content_type,
        year_from=year_from,
        year_to=year_to,
        country=country,
        tag=tag,
        limit=limit,
    )
