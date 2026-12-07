"""Saved classification rules CRUD, preview, and retroactive bulk apply."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from lifescribe.classify.rules import apply_all_rules, apply_rule, preview_rule

router = APIRouter(prefix="/api/rules", tags=["rules"])


class RuleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    priority: int = Field(default=100, ge=0, le=10000)
    enabled: bool = True
    conditions: dict[str, Any] = Field(default_factory=dict)
    actions: dict[str, Any] = Field(default_factory=dict)


class RuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    priority: int | None = Field(default=None, ge=0, le=10000)
    enabled: bool | None = None
    conditions: dict[str, Any] | None = None
    actions: dict[str, Any] | None = None


class RulePreviewRequest(BaseModel):
    conditions: dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(default=25, ge=1, le=100)


class RuleApplyOptions(BaseModel):
    respect_manual: bool = True


@router.get("")
def list_rules(request: Request) -> list[dict[str, Any]]:
    return request.app.state.runtime.rules.list_rules()


@router.post("")
def create_rule(request: Request, body: RuleCreateRequest) -> dict[str, Any]:
    return request.app.state.runtime.rules.create(
        name=body.name,
        priority=body.priority,
        enabled=body.enabled,
        conditions=body.conditions,
        actions=body.actions,
    )


@router.patch("/{rule_id}")
def update_rule(request: Request, rule_id: str, body: RuleUpdateRequest) -> dict[str, Any]:
    fields = body.model_fields_set
    kwargs: dict[str, Any] = {}
    for key in ("name", "priority", "enabled", "conditions", "actions"):
        if key in fields:
            kwargs[key] = getattr(body, key)
    updated = request.app.state.runtime.rules.update(rule_id, **kwargs)
    if not updated:
        raise HTTPException(status_code=404, detail="Classification rule not found.")
    return updated


@router.delete("/{rule_id}")
def delete_rule(request: Request, rule_id: str) -> dict[str, Any]:
    if not request.app.state.runtime.rules.delete(rule_id):
        raise HTTPException(status_code=404, detail="Classification rule not found.")
    return {"deleted": True, "rule_id": rule_id}


@router.post("/preview")
def preview_adhoc_rule(request: Request, body: RulePreviewRequest) -> dict[str, Any]:
    return preview_rule(request.app.state.runtime.db, body.conditions, limit=body.limit)


@router.post("/{rule_id}/preview")
def preview_saved_rule(request: Request, rule_id: str) -> dict[str, Any]:
    rt = request.app.state.runtime
    rule = rt.rules.get(rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Classification rule not found.")
    return preview_rule(rt.db, rule["conditions"])


@router.post("/{rule_id}/apply")
def apply_saved_rule(
    request: Request,
    rule_id: str,
    body: RuleApplyOptions | None = None,
) -> dict[str, Any]:
    rt = request.app.state.runtime
    rule = rt.rules.get(rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Classification rule not found.")
    opts = body or RuleApplyOptions()
    return apply_rule(rt.db, rule, respect_manual=opts.respect_manual)


@router.post("/apply-all")
def apply_all_saved_rules(
    request: Request,
    body: RuleApplyOptions | None = None,
) -> dict[str, Any]:
    rt = request.app.state.runtime
    opts = body or RuleApplyOptions()
    return apply_all_rules(rt.db, respect_manual=opts.respect_manual)
