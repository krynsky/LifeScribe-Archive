"""Hybrid RRF search and background sqlite-vec embeddings router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["search-embeddings"])


class EmbeddingConfigRequest(BaseModel):
    provider: str = Field(pattern="^(none|fastembed|openai_compatible)$")
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=1000)
    allow_lan: bool | None = None
    allow_cloud: bool | None = None


class EmbeddingRunRequest(BaseModel):
    force_rebuild: bool = False


@router.get("/search/hybrid")
def hybrid_search(
    request: Request,
    q: str = Query(..., min_length=1, max_length=2000),
    domain: str | None = None,
    content_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    country: str | None = None,
    city: str | None = None,
    tag: str | None = None,
    privacy_label: str | None = None,
    limit: int = Query(12, ge=1, le=50),
    use_semantic: bool = True,
) -> dict[str, Any]:
    return request.app.state.runtime.hybrid.search(
        q,
        domain=domain,
        content_type=content_type,
        date_from=date_from,
        date_to=date_to,
        country=country,
        city=city,
        tag=tag,
        privacy_label=privacy_label,
        limit=limit,
        use_semantic=use_semantic,
    )


@router.get("/embeddings/status")
def embeddings_status(request: Request) -> dict[str, Any]:
    return request.app.state.runtime.embedder.get_status()


@router.put("/embeddings/config")
def save_embeddings_config(request: Request, body: EmbeddingConfigRequest) -> dict[str, Any]:
    rt = request.app.state.runtime
    rt.embedder.save_config(body.model_dump(exclude_none=True))
    return rt.embedder.get_status()


@router.post("/embeddings/run")
def run_embeddings(request: Request, body: EmbeddingRunRequest | None = None) -> dict[str, Any]:
    opts = body or EmbeddingRunRequest()
    return request.app.state.runtime.embedder.enqueue_embed(force_rebuild=opts.force_rebuild)


@router.post("/embeddings/cancel/{job_id}")
def cancel_embedding_job(request: Request, job_id: str) -> dict[str, Any]:
    job = request.app.state.runtime.embedder.cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Embedding job not found.")
    return job
