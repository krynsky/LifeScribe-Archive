"""Items explorer, FTS5 search, facets, manual annotations, bulk triage, thumbnails, and originals."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from lifescribe.classify.rules import CONTENT_TYPES, SOURCE_PLATFORMS
from lifescribe.extractors.media_metadata import PHOTO_EXTENSIONS, generate_thumbnail

router = APIRouter(prefix="/api/items", tags=["items"])


class ManualTagInput(BaseModel):
    tag_type: str = Field(default="keyword", max_length=40)
    value: str = Field(min_length=1, max_length=200)


class ManualDateInput(BaseModel):
    date_value: str = Field(min_length=4, max_length=40)
    date_type: str = Field(default="document_date", max_length=40)


class ManualLocationInput(BaseModel):
    latitude: float | None = None
    longitude: float | None = None
    country: str | None = Field(default=None, max_length=120)
    region: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=120)
    place_label: str | None = Field(default=None, max_length=240)
    visited_at: str | None = Field(default=None, max_length=40)


class ItemAnnotationsRequest(BaseModel):
    domain: str | None = Field(default=None, max_length=100)
    privacy_label: str | None = Field(default=None, max_length=40)
    user_notes: str | None = Field(default=None, max_length=20000)
    manual_tags: list[ManualTagInput] | None = Field(default=None, max_length=150)
    manual_dates: list[ManualDateInput] | None = Field(default=None, max_length=50)
    manual_locations: list[ManualLocationInput] | None = Field(default=None, max_length=50)


class BulkTriageRequest(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=1000)
    domain: str | None = Field(default=None, max_length=100)
    privacy_label: str | None = Field(default=None, max_length=40)
    add_tags: list[ManualTagInput] | None = Field(default=None, max_length=50)
    remove_tags: list[str] | None = Field(default=None, max_length=50)


class PurgeMissingRequest(BaseModel):
    item_ids: list[str] | None = Field(default=None, max_length=5000)
    source_id: str | None = Field(default=None, max_length=100)


@router.get("")
def search_items(
    request: Request,
    q: str = Query("", max_length=2000),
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
    sort: str = Query("relevance", pattern="^(relevance|date_desc|date_asc|updated_desc|title_asc|size_desc)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    return request.app.state.runtime.items.search_items(
        q=q,
        domain=domain,
        content_type=content_type,
        source_platform=source_platform,
        extraction_status=extraction_status,
        availability=availability,
        source_id=source_id,
        privacy_label=privacy_label,
        year_from=year_from,
        year_to=year_to,
        country=country,
        city=city,
        tag=tag,
        tag_type=tag_type,
        unclassified_only=unclassified_only,
        include_children=include_children,
        sort=sort,
        offset=offset,
        limit=limit,
    )


@router.get("/facets")
def get_facets(request: Request) -> dict[str, Any]:
    rt = request.app.state.runtime
    facets = rt.items.get_facets()
    facets["canonical_domains"] = rt.settings.get_domains()
    facets["canonical_content_types"] = list(CONTENT_TYPES)
    facets["canonical_platforms"] = list(SOURCE_PLATFORMS)
    return facets


@router.post("/bulk-triage")
def bulk_triage(request: Request, body: BulkTriageRequest) -> dict[str, Any]:
    updated = request.app.state.runtime.items.bulk_triage(
        body.item_ids,
        domain=body.domain,
        privacy_label=body.privacy_label,
        add_tags=[t.model_dump() for t in body.add_tags] if body.add_tags is not None else None,
        remove_tags=body.remove_tags,
    )
    return {"updated": updated}


@router.post("/purge-missing")
def purge_missing_items(request: Request, body: PurgeMissingRequest) -> dict[str, Any]:
    """Permanently delete imported data for missing items (never deletes original files or offline items)."""
    rt = request.app.state.runtime
    if body.item_ids is not None:
        # Restrict purge to items that are actually marked missing so available/offline items aren't accidentally dropped
        all_missing = set(rt.items.list_missing_ids(source_id=body.source_id))
        target_ids = [iid for iid in body.item_ids if iid in all_missing]
    else:
        target_ids = rt.items.list_missing_ids(source_id=body.source_id)
    res = rt.items.delete_items(target_ids, thumbnails_dir=rt.storage.thumbnails_dir)
    return res


@router.get("/{item_id}")
def get_item(request: Request, item_id: str) -> dict[str, Any]:
    item = request.app.state.runtime.items.get_detail(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found.")
    return item


@router.patch("/{item_id}")
def patch_item_annotations(request: Request, item_id: str, body: ItemAnnotationsRequest) -> dict[str, Any]:
    rt = request.app.state.runtime
    fields = body.model_fields_set
    kwargs: dict[str, Any] = {}
    if "domain" in fields:
        kwargs["domain"] = body.domain
    if "privacy_label" in fields:
        kwargs["privacy_label"] = body.privacy_label
    if "user_notes" in fields:
        kwargs["user_notes"] = body.user_notes
    if "manual_tags" in fields and body.manual_tags is not None:
        kwargs["manual_tags"] = [t.model_dump() for t in body.manual_tags]
    if "manual_dates" in fields and body.manual_dates is not None:
        kwargs["manual_dates"] = [d.model_dump() for d in body.manual_dates]
    if "manual_locations" in fields and body.manual_locations is not None:
        kwargs["manual_locations"] = [loc.model_dump() for loc in body.manual_locations]

    updated = rt.items.update_manual_annotations(item_id, **kwargs)
    if not updated:
        raise HTTPException(status_code=404, detail="Item not found.")
    return updated


@router.post("/{item_id}/rescan")
def rescan_single_item(request: Request, item_id: str) -> dict[str, Any]:
    """Force re-extraction of a single item in place (refreshes XMP/EXIF/text while preserving manual annotations and OCR)."""
    rt = request.app.state.runtime
    if not rt.items.get_detail(item_id):
        raise HTTPException(status_code=404, detail="Item not found.")
    return rt.scanner.rescan_item_sync(item_id)


@router.delete("/{item_id}")
def delete_single_item(request: Request, item_id: str) -> dict[str, Any]:
    """Delete a single item and all its imported data from the index (original file on disk is never touched)."""
    rt = request.app.state.runtime
    res = rt.items.delete_items([item_id], thumbnails_dir=rt.storage.thumbnails_dir)
    if res["deleted"] == 0:
        raise HTTPException(status_code=404, detail="Item not found.")
    return {**res, "deleted": True, "item_id": item_id}


def _resolve_verified_original(item: dict[str, Any]) -> Path | None:
    """Resolve item's canonical file path and verify it stays strictly within its registered source root."""
    if item.get("parent_item_id"):
        return None
    source_root = item.get("source_root_path")
    canonical = item.get("canonical_path")
    if not source_root or not canonical:
        return None
    try:
        root_p = Path(source_root).resolve()
        file_p = Path(canonical).resolve()
        if not file_p.is_relative_to(root_p):
            return None
        if not file_p.is_file():
            return None
        return file_p
    except OSError:
        return None


@router.get("/{item_id}/thumbnail")
def get_thumbnail(request: Request, item_id: str) -> Response:
    rt = request.app.state.runtime
    item = rt.items.get_detail(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found.")
    if item["extension"].lower() not in PHOTO_EXTENSIONS:
        raise HTTPException(status_code=404, detail="No thumbnail available for this item type.")

    safe_hash = item["content_hash"].replace(":", "_")
    cached = rt.storage.thumbnails_dir / f"{safe_hash}.jpg"
    if cached.is_file():
        return FileResponse(cached, media_type="image/jpeg")

    orig = _resolve_verified_original(item)
    if not orig:
        raise HTTPException(status_code=404, detail="Original image is unavailable.")

    if generate_thumbnail(orig, cached, max_dim=600) and cached.is_file():
        return FileResponse(cached, media_type="image/jpeg")

    # In-memory fallback if cache write failed
    try:
        with Image.open(orig) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((600, 600))
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="JPEG", quality=82)
        return Response(buf.getvalue(), media_type="image/jpeg")
    except Exception:
        raise HTTPException(status_code=422, detail="Could not generate image preview.") from None


@router.get("/{item_id}/original")
def get_original(request: Request, item_id: str) -> FileResponse:
    rt = request.app.state.runtime
    item = rt.items.get_detail(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found.")
    orig = _resolve_verified_original(item)
    if not orig:
        raise HTTPException(status_code=404, detail="Original file is offline, missing, or virtual.")
    return FileResponse(orig, media_type="application/octet-stream", filename=orig.name)
