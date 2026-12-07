"""Background jobs router (scan, reclassify, migrate)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("")
def list_jobs(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    job_type: str | None = None,
) -> list[dict[str, Any]]:
    return request.app.state.runtime.jobs.list_jobs(limit=limit, job_type=job_type)


@router.get("/{job_id}")
def get_job(request: Request, job_id: str) -> dict[str, Any]:
    job = request.app.state.runtime.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.post("/{job_id}/cancel")
def cancel_job(request: Request, job_id: str) -> dict[str, Any]:
    job = request.app.state.runtime.scanner.cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job
