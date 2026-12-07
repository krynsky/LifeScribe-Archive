"""Phase 4 router: optional Whisper transcription, PDF OCR, Obsidian/JSON exports, and LAN auth."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from lifescribe.export.obsidian import build_portable_json_export, export_obsidian_vault

router = APIRouter(prefix="/api", tags=["enrichment-export-auth"])

LAN_COOKIE_NAME = "lifescribe_lan_session"


def compute_lan_cookie_value(lan_token: str) -> str:
    return hmac.new(lan_token.encode("utf-8"), b"lifescribe-lan-session-v1", hashlib.sha256).hexdigest()


def is_lan_request_authenticated(request: Request, lan_token: str) -> bool:
    if not lan_token:
        return True
    auth_header = (request.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        supplied = auth_header[7:].strip()
        if supplied and hmac.compare_digest(supplied, lan_token):
            return True
    cookie_val = (request.cookies.get(LAN_COOKIE_NAME) or "").strip()
    if cookie_val and hmac.compare_digest(cookie_val, compute_lan_cookie_value(lan_token)):
        return True
    return False


class LanLoginRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)


class EnrichmentConfigRequest(BaseModel):
    whisper_provider: str | None = Field(default=None, pattern="^(none|faster_whisper|openai_compatible)$")
    whisper_model: str | None = Field(default=None, max_length=120)
    whisper_device: str | None = Field(default=None, pattern="^(auto|cpu|cuda)$")
    whisper_base_url: str | None = Field(default=None, max_length=1000)
    whisper_language: str | None = Field(default=None, max_length=24)
    allow_lan: bool | None = None
    allow_cloud: bool | None = None
    ocr_enabled: bool | None = None
    ocr_language: str | None = Field(default=None, max_length=32)
    ocr_max_pages: int | None = Field(default=None, ge=1, le=500)


class EnrichmentRunRequest(BaseModel):
    item_ids: list[str] | None = Field(default=None, max_length=200)
    limit: int = Field(default=25, ge=1, le=200)
    target: str = Field(default="pdfs", pattern="^(pdfs|images|all)$")


class ObsidianExportRequest(BaseModel):
    target_dir: str = Field(min_length=1, max_length=1000)
    domain: str | None = None
    year_from: int | None = Field(default=None, ge=1800, le=2100)
    year_to: int | None = Field(default=None, ge=1800, le=2100)
    include_restricted: bool = False
    include_chunks: bool = True
    limit: int = Field(default=2000, ge=1, le=10000)


@router.get("/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    lan_token = getattr(request.app.state, "lan_token", "") or ""
    return {
        "lan_auth_enabled": bool(lan_token),
        "authenticated": is_lan_request_authenticated(request, lan_token),
    }


@router.post("/auth/login")
def auth_login(request: Request, response: Response, body: LanLoginRequest) -> dict[str, Any]:
    lan_token = getattr(request.app.state, "lan_token", "") or ""
    if not lan_token:
        return {"lan_auth_enabled": False, "authenticated": True}
    if not hmac.compare_digest(body.token.strip(), lan_token):
        raise HTTPException(status_code=401, detail="Invalid LAN access token.")
    response.set_cookie(
        key=LAN_COOKIE_NAME,
        value=compute_lan_cookie_value(lan_token),
        httponly=True,
        samesite="strict",
        secure=(request.url.scheme == "https"),
        max_age=60 * 60 * 24 * 14,
    )
    return {"lan_auth_enabled": True, "authenticated": True}


@router.post("/auth/logout")
def auth_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(key=LAN_COOKIE_NAME)
    return {"authenticated": False}


@router.get("/enrichment/status")
def enrichment_status(request: Request) -> dict[str, Any]:
    return request.app.state.runtime.enrichment.get_status()


@router.put("/enrichment/config")
def save_enrichment_config(request: Request, body: EnrichmentConfigRequest) -> dict[str, Any]:
    rt = request.app.state.runtime
    patch = {k: getattr(body, k) for k in body.model_fields_set}
    rt.enrichment.save_config(patch)
    return rt.enrichment.get_status()


@router.post("/enrichment/transcribe")
def run_transcription(request: Request, body: EnrichmentRunRequest | None = None) -> dict[str, Any]:
    opts = body or EnrichmentRunRequest()
    return request.app.state.runtime.enrichment.enqueue_transcription(item_ids=opts.item_ids, limit=opts.limit)


@router.post("/enrichment/ocr")
def run_ocr(request: Request, body: EnrichmentRunRequest | None = None) -> dict[str, Any]:
    opts = body or EnrichmentRunRequest()
    return request.app.state.runtime.enrichment.enqueue_ocr(
        item_ids=opts.item_ids,
        limit=opts.limit,
        target=opts.target,
    )


@router.post("/enrichment/cancel/{job_id}")
def cancel_enrichment(request: Request, job_id: str) -> dict[str, Any]:
    job = request.app.state.runtime.enrichment.cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Enrichment job not found.")
    return job


@router.post("/export/obsidian")
def export_obsidian(request: Request, body: ObsidianExportRequest) -> dict[str, Any]:
    rt = request.app.state.runtime
    protected: list[Path] = [rt.storage.data_dir]
    for src in rt.sources.list_sources():
        if src.get("root_path"):
            protected.append(Path(src["root_path"]))
    return export_obsidian_vault(
        rt.db,
        body.target_dir,
        protected_roots=protected,
        domain=body.domain,
        year_from=body.year_from,
        year_to=body.year_to,
        include_restricted=body.include_restricted,
        include_chunks=body.include_chunks,
        limit=body.limit,
    )


@router.get("/export/json")
def export_portable_json(
    request: Request,
    domain: str | None = None,
    year_from: int | None = Query(default=None, ge=1800, le=2100),
    year_to: int | None = Query(default=None, ge=1800, le=2100),
    include_restricted: bool = False,
    include_chunks: bool = False,
    limit: int = Query(default=5000, ge=1, le=10000),
) -> Response:
    payload = build_portable_json_export(
        request.app.state.runtime.db,
        domain=domain,
        year_from=year_from,
        year_to=year_to,
        include_restricted=include_restricted,
        include_chunks=include_chunks,
        limit=limit,
    )
    return Response(
        content=json.dumps(payload, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="lifescribe_archive_export.json"'},
    )
