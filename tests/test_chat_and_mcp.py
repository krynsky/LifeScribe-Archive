"""Phase 3 tests: privacy boundary, mocked-LLM tool-calling & fallback RAG chat, citation verification, AI triage queue, and MCP server contract."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from lifescribe.api.app import create_app
from lifescribe.llm.privacy import validate_endpoint
from lifescribe.mcp_server import create_mcp_server

HEADERS = {"X-LifeScribe-Request": "1"}


def _wait_job(client: TestClient, job_id: str) -> dict:
    for _ in range(150):
        jr = client.get(f"/api/jobs/{job_id}").json()
        if jr["status"] in ("completed", "failed", "cancelled"):
            return jr
        time.sleep(0.05)
    raise AssertionError("Job timed out")


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


def test_privacy_boundary_blocks_unapproved_cloud_and_insecure_http() -> None:
    # Loopback always allowed
    ep_local = validate_endpoint("http://127.0.0.1:11434/v1", allow_lan=False, allow_cloud=False)
    assert ep_local.locality == "loopback"

    # Private LAN GPU allowed when allow_lan=True, blocked when False
    ep_lan = validate_endpoint("http://192.168.1.42:11434/v1", allow_lan=True, allow_cloud=False)
    assert ep_lan.locality == "lan"
    with pytest.raises(ValueError, match="LAN model access is disabled"):
        validate_endpoint("http://192.168.1.42:11434/v1", allow_lan=False, allow_cloud=False)

    # Cloud blocked by default unless allow_cloud=True
    with pytest.raises(ValueError, match="Cloud / remote AI access is disabled"):
        validate_endpoint("https://api.openai.com/v1", allow_lan=True, allow_cloud=False)

    # Cloud requires HTTPS even when opted in
    with pytest.raises(ValueError, match="must use HTTPS"):
        validate_endpoint("http://api.openai.com/v1", allow_lan=True, allow_cloud=True)

    # Opted-in HTTPS cloud passes
    ep_cloud = validate_endpoint("https://api.openai.com/v1", allow_lan=True, allow_cloud=True)
    assert ep_cloud.locality == "cloud"

    # Embedded credentials rejected
    with pytest.raises(ValueError, match="valid HTTP"):
        validate_endpoint("https://user:secret@api.openai.com/v1", allow_cloud=True)


def test_chat_tool_calling_fallback_rag_citations_ai_triage_and_mcp(
    synthetic_vault: Path, tmp_path: Path
) -> None:
    call_counter = {"n": 0, "mode": "tool_calling"}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "mock-local-7b"}]})

        body = json.loads(request.content.decode("utf-8"))
        call_counter["n"] += 1

        # AI triage JSON classification call
        if any("You classify untrusted personal archive items" in (m.get("content") or "") for m in body["messages"]):
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": json.dumps(
                                    {
                                        "domain": "Health",
                                        "content_type": "health_record",
                                        "tags": ["dental", "kaiser"],
                                        "document_date": "2024-02-10",
                                        "rationale": "Dental cleaning invoice from Kaiser Clinic.",
                                    }
                                ),
                            },
                            "finish_reason": "stop",
                        }
                    ]
                },
            )

        # Fallback RAG test mode: reject tools with 400, then stream SSE on fallback!
        if call_counter["mode"] == "fallback_rag":
            if body.get("tools"):
                return httpx.Response(400, text="Model does not support tools")
            sse_body = (
                'data: {"choices":[{"delta":{"reasoning_content":"Checking evidence [S1]."}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"You stopped for croissants near Notre-Dame [S1]."}}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=sse_body, headers={"content-type": "text/event-stream"})

        # Tool-calling mode: step 1 calls search_archive, step 2 returns grounded cited answer
        has_tool_result = any(m.get("role") == "tool" for m in body["messages"])
        if not has_tool_result:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "reasoning_content": "I should search the archive for croissants.",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "search_archive",
                                            "arguments": json.dumps({"query": "croissants"}),
                                        },
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "According to your Paris walking tour transcript, you stopped near Notre-Dame for fresh croissants [S1].",
                        },
                        "finish_reason": "stop",
                    }
                ]
            },
        )

    transport = httpx.MockTransport(_mock_handler)
    app = create_app(data_dir=tmp_path / "data", llm_transport=transport)

    with TestClient(app) as client:
        prev = client.post("/api/sources/preview", json={"root_path": str(synthetic_vault)}, headers=HEADERS).json()
        created = client.post(
            "/api/sources",
            json={
                "name": "Vault",
                "root_path": str(synthetic_vault),
                "folder_domain_map": prev["proposed_folder_domain_map"],
                "auto_scan": True,
            },
            headers=HEADERS,
        ).json()
        assert _wait_job(client, created["job"]["id"])["status"] == "completed"

        # 1. Evidence-only mode (provider == 'none') works with zero outbound LLM calls
        r_ev = client.post("/api/chat/send", json={"message": "croissants"}, headers=HEADERS)
        assert r_ev.status_code == 200
        ev_events = _parse_sse(r_ev.text)
        assert any(name == "retrieval" for name, _ in ev_events)
        assert any(name == "done" and d["finish_reason"] == "evidence_only" for name, d in ev_events)
        assert call_counter["n"] == 0  # ZERO LLM calls!

        # 1b. Natural-language places + year question works in Evidence-Only mode without LLM
        r_places = client.post("/api/chat/send", json={"message": "What places did I visit in 2023?"}, headers=HEADERS)
        assert r_places.status_code == 200
        places_events = _parse_sse(r_places.text)
        places_text = "".join(d.get("delta", "") for n, d in places_events if n == "chunk")
        assert "Japan" in places_text
        assert "Kyoto" in places_text
        assert "lab_results" not in places_text
        assert any(n == "tool_call" and d["tool"] == "filter_timeline_and_places" for n, d in places_events)
        assert call_counter["n"] == 0

        # 1c. Natural-language question with stopwords & OR keywords works via tiered FTS5
        r_nl = client.post(
            "/api/chat/send",
            json={"message": "What blog posts did I write about hiking or croissants?"},
            headers=HEADERS,
        )
        assert r_nl.status_code == 200
        nl_events = _parse_sse(r_nl.text)
        nl_text = "".join(d.get("delta", "") for n, d in nl_events if n == "chunk")
        assert "[S1]" in nl_text
        assert "hiking mount rainier" in nl_text.lower()
        assert call_counter["n"] == 0

        # 1d. Stats question works deterministically in Evidence-Only mode
        r_stats = client.post("/api/chat/send", json={"message": "How many items are in my archive?"}, headers=HEADERS)
        assert r_stats.status_code == 200
        stats_events = _parse_sse(r_stats.text)
        stats_text = "".join(d.get("delta", "") for n, d in stats_events if n == "chunk")
        assert "Indexed items:" in stats_text
        assert call_counter["n"] == 0

        # 2. Configure local Ollama provider & test connection
        r_cfg = client.put(
            "/api/llm/config",
            json={
                "provider": "ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "mock-local-7b",
                "enable_tool_calling": True,
            },
            headers=HEADERS,
        )
        assert r_cfg.status_code == 200
        r_test = client.post("/api/llm/test", headers=HEADERS)
        assert r_test.status_code == 200
        assert "mock-local-7b" in r_test.json()["models"]

        # 3. Tool-calling chat turn with verified [S1] citation + reasoning
        call_counter["mode"] = "tool_calling"
        r_tc = client.post("/api/chat/send", json={"message": "Where did I get croissants?"}, headers=HEADERS)
        assert r_tc.status_code == 200
        tc_events = _parse_sse(r_tc.text)
        names = [n for n, _ in tc_events]
        assert "tool_call" in names
        assert "reasoning" in names
        assert "citations" in names
        cites_payload = next(d for n, d in tc_events if n == "citations")
        assert len(cites_payload["citations"]) == 1
        assert cites_payload["citations"][0]["marker"] == "S1"
        assert cites_payload["citations"][0]["resolved"] is True

        # 4. Graceful auto-fallback to single-pass streaming Hybrid RAG when model rejects tools
        call_counter["mode"] = "fallback_rag"
        r_fb = client.post("/api/chat/send", json={"message": "croissants"}, headers=HEADERS)
        assert r_fb.status_code == 200
        fb_events = _parse_sse(r_fb.text)
        assert any(n == "reasoning" and "Checking evidence" in d["delta"] for n, d in fb_events)
        assert any(n == "chunk" and "Notre-Dame" in d["delta"] for n, d in fb_events)
        fb_cites = next(d for n, d in fb_events if n == "citations")
        assert fb_cites["citations"][0]["resolved"] is True

        # 5. Optional AI Classification Suggestion Queue (never mutates until approved!)
        r_gen = client.post("/api/ai-triage/generate", json={"limit": 5}, headers=HEADERS)
        assert r_gen.status_code == 200
        assert r_gen.json()["suggestions_created"] >= 1

        pending = client.get("/api/ai-triage/suggestions", params={"status": "pending"}).json()
        assert len(pending) >= 1
        kaiser_sug = next(s for s in pending if "kaiser" in s["title"].lower())
        # Verify item was NOT silently mutated before approval
        item_before = client.get(f"/api/items/{kaiser_sug['item_id']}").json()
        assert item_before["domain"] == "Misc"

        # Approve suggestion -> item updates to Health with domain_source='llm_suggested'
        r_app = client.post(
            "/api/ai-triage/approve", json={"suggestion_ids": [kaiser_sug["id"]]}, headers=HEADERS
        )
        assert r_app.status_code == 200
        assert r_app.json()["approved"] == 1
        item_after = client.get(f"/api/items/{kaiser_sug['item_id']}").json()
        assert item_after["domain"] == "Health"
        assert item_after["domain_source"] == "llm_suggested"

        # 6. MCP Info endpoint + Local MCP Server Tool Contract tests
        mcp_info = client.get("/api/mcp/info").json()
        assert set(mcp_info["tools"]) == {
            "search_archive",
            "filter_timeline_and_places",
            "get_archive_stats",
            "get_item_details",
        }
        assert Path(mcp_info["args"][0]).is_file(), f"run.py missing at {mcp_info['args'][0]}"

        mcp_server = create_mcp_server(tools_service=app.state.runtime.tools)

        async def _verify_mcp() -> None:
            tools_list = await mcp_server.list_tools()
            tool_names = {t.name for t in tools_list}
            assert tool_names == {
                "search_archive",
                "filter_timeline_and_places",
                "get_archive_stats",
                "get_item_details",
            }
            res_search = await mcp_server.call_tool("search_archive", {"query": "croissants"})
            payload_text = str(res_search)
            assert "paris_walk" in payload_text

            res_stats = await mcp_server.call_tool("get_archive_stats", {"group_by": "overview"})
            assert "total_items" in str(res_stats)

            res_tl = await mcp_server.call_tool("filter_timeline_and_places", {"country": "Japan"})
            assert "Japan" in str(res_tl)

            res_det = await mcp_server.call_tool(
                "get_item_details", {"item_id": kaiser_sug["item_id"], "include_chunks": True}
            )
            assert "kaiser_dental_invoice" in str(res_det)

        asyncio.run(_verify_mcp())
