"""LLM config, async SSE streaming multi-turn chat, AI triage review queue, and Local MCP setup info."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["chat-llm-mcp"])

PROJECT_ROOT = Path(__file__).resolve().parents[5]


class LLMConfigRequest(BaseModel):
    provider: str = Field(pattern="^(none|ollama|lmstudio|openai|github_models|custom)$")
    base_url: str | None = Field(default=None, max_length=1000)
    model: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=4096)
    allow_lan: bool | None = None
    allow_cloud: bool | None = None
    enable_tool_calling: bool | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)


class LLMProviderCreateRequest(BaseModel):
    display_name: str = Field(default="", max_length=120)
    provider: str = Field(pattern="^(ollama|lmstudio|openai|github_models|custom)$")
    base_url: str = Field(min_length=1, max_length=1000)
    model: str = Field(default="", max_length=200)
    api_key: str | None = Field(default=None, max_length=4096)
    allow_lan: bool = True
    allow_cloud: bool = False
    enable_tool_calling: bool = True
    temperature: float = Field(default=0.15, ge=0.0, le=2.0)
    set_active: bool = False


class LLMProviderUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    provider: str | None = Field(default=None, pattern="^(ollama|lmstudio|openai|github_models|custom)$")
    base_url: str | None = Field(default=None, max_length=1000)
    model: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=4096)
    allow_lan: bool | None = None
    allow_cloud: bool | None = None
    enable_tool_calling: bool | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)


class LLMProviderActivateRequest(BaseModel):
    model: str | None = Field(default=None, max_length=200)


class ChatSendRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    provider_id: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=200)


class AITriageGenerateRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=40)


class AITriageReviewRequest(BaseModel):
    suggestion_ids: list[str] = Field(min_length=1, max_length=200)


@router.get("/llm/config")
def get_llm_config(request: Request) -> dict[str, Any]:
    return request.app.state.runtime.llm.get_public_config()


@router.put("/llm/config")
def save_llm_config(request: Request, body: LLMConfigRequest) -> dict[str, Any]:
    patch = {k: getattr(body, k) for k in body.model_fields_set}
    return request.app.state.runtime.llm.save_config(patch)


@router.post("/llm/test")
async def test_llm_connection(request: Request) -> dict[str, Any]:
    return await request.app.state.runtime.llm.test_connection()


@router.get("/llm/providers")
def list_llm_providers(request: Request) -> dict[str, Any]:
    return request.app.state.runtime.llm.list_providers()


@router.post("/llm/providers")
def create_llm_provider(request: Request, body: LLMProviderCreateRequest) -> dict[str, Any]:
    data = body.model_dump(exclude={"set_active"})
    return request.app.state.runtime.llm.create_provider(data, set_active=body.set_active)


@router.put("/llm/providers/{provider_id}")
def update_llm_provider(
    request: Request, provider_id: str, body: LLMProviderUpdateRequest
) -> dict[str, Any]:
    patch = {k: getattr(body, k) for k in body.model_fields_set}
    return request.app.state.runtime.llm.update_provider(provider_id, patch)


@router.delete("/llm/providers/{provider_id}")
def delete_llm_provider(request: Request, provider_id: str) -> dict[str, Any]:
    if not request.app.state.runtime.llm.delete_provider(provider_id):
        raise HTTPException(status_code=404, detail="Saved provider not found.")
    return {"deleted": True, "provider_id": provider_id}


@router.post("/llm/providers/{provider_id}/activate")
def activate_llm_provider(
    request: Request,
    provider_id: str,
    body: LLMProviderActivateRequest | None = None,
) -> dict[str, Any]:
    opts = body or LLMProviderActivateRequest()
    return request.app.state.runtime.llm.activate_provider(provider_id, model=opts.model)


@router.get("/llm/providers/{provider_id}/models")
async def probe_llm_provider_models(request: Request, provider_id: str) -> dict[str, Any]:
    return await request.app.state.runtime.llm.probe_provider_models(provider_id)


@router.get("/mcp/info")
def get_mcp_info(request: Request) -> dict[str, Any]:
    rt = request.app.state.runtime
    py_exe = str(Path(sys.executable).resolve())
    run_py = str((PROJECT_ROOT / "run.py").resolve())
    data_dir = str(rt.storage.data_dir)

    server_entry = {
        "command": py_exe,
        "args": [run_py, "--mcp", "--data-dir", data_dir],
    }
    return {
        "server_name": "lifescribe-archive",
        "transport": "stdio",
        "read_only": True,
        "tools": [
            "search_archive",
            "filter_timeline_and_places",
            "get_archive_stats",
            "get_item_details",
        ],
        "command": py_exe,
        "args": [run_py, "--mcp", "--data-dir", data_dir],
        "cli_command": f'"{py_exe}" "{run_py}" --mcp --data-dir "{data_dir}"',
        "claude_desktop_json": {"mcpServers": {"lifescribe-archive": server_entry}},
        "gemini_cli_json": {"mcpServers": {"lifescribe-archive": server_entry}},
        "codex_toml": (
            "[mcp_servers.lifescribe_archive]\n"
            f'command = "{py_exe.replace(chr(92), "/")}"\n'
            f'args = ["{run_py.replace(chr(92), "/")}", "--mcp", "--data-dir", "{data_dir.replace(chr(92), "/")}"]\n'
        ),
    }


@router.get("/chat/sessions")
def list_chat_sessions(request: Request, limit: int = Query(50, ge=1, le=200)) -> list[dict[str, Any]]:
    return request.app.state.runtime.chat_repo.list_sessions(limit=limit)


@router.get("/chat/sessions/{session_id}")
def get_chat_session(request: Request, session_id: str) -> dict[str, Any]:
    session = request.app.state.runtime.chat_repo.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return session


@router.delete("/chat/sessions/{session_id}")
def delete_chat_session(request: Request, session_id: str) -> dict[str, Any]:
    if not request.app.state.runtime.chat_repo.delete_session(session_id):
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return {"deleted": True, "session_id": session_id}


@router.post("/chat/send")
async def chat_send_sse(request: Request, body: ChatSendRequest) -> StreamingResponse:
    orchestrator = request.app.state.runtime.orchestrator

    async def _event_gen():
        try:
            async for ev in orchestrator.send_stream(
                message=body.message,
                session_id=body.session_id,
                filters=body.filters,
                provider_id=body.provider_id,
                model=body.model,
            ):
                yield ev.to_sse()
        except Exception as exc:
            import json
            import logging

            logging.getLogger(__name__).exception("Unhandled error during chat SSE stream")
            yield f"event: error\ndata: {json.dumps({'detail': str(exc)})}\n\n"

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/ai-triage/suggestions")
def list_ai_suggestions(
    request: Request,
    status: str = Query("pending", pattern="^(pending|approved|rejected|all)$"),
    limit: int = Query(100, ge=1, le=200),
) -> list[dict[str, Any]]:
    return request.app.state.runtime.ai_triage.list_suggestions(status=status, limit=limit)


@router.post("/ai-triage/generate")
async def generate_ai_suggestions(
    request: Request,
    body: AITriageGenerateRequest | None = None,
) -> dict[str, Any]:
    opts = body or AITriageGenerateRequest()
    return await request.app.state.runtime.ai_triage.generate_suggestions(limit=opts.limit)


@router.post("/ai-triage/approve")
def approve_ai_suggestions(request: Request, body: AITriageReviewRequest) -> dict[str, Any]:
    return request.app.state.runtime.ai_triage.approve_suggestions(body.suggestion_ids)


@router.post("/ai-triage/reject")
def reject_ai_suggestions(request: Request, body: AITriageReviewRequest) -> dict[str, Any]:
    return request.app.state.runtime.ai_triage.reject_suggestions(body.suggestion_ids)
