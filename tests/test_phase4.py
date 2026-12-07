"""Phase 4 tests: Social/LifeScribe parsers, Whisper & OCR workers, Obsidian/JSON export, and LAN auth."""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient
from lifescribe.api.app import create_app
from lifescribe.extractors.registry import ExtractorRegistry

HEADERS = {"X-LifeScribe-Request": "1"}


def _wait_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


def test_facebook_twitter_and_lifescribe_export_parsers(tmp_path: Path) -> None:
    registry = ExtractorRegistry()

    # 1. Facebook Takeout Posts JSON (with Latin-1 UTF-8 mojibake & place GPS)
    fb_posts = tmp_path / "your_posts_1.json"
    fb_posts.write_text(
        json.dumps(
            [
                {
                    "timestamp": 1684152000,
                    "title": "Alex updated their status.",
                    "data": [{"post": "Morning coffee in Paris \u00e2\u0080\u0094 best day! #travel #paris"}],
                    "attachments": [
                        {
                            "data": [
                                {
                                    "place": {
                                        "name": "Cafe de Flore",
                                        "coordinate": {"latitude": 48.854, "longitude": 2.3325},
                                    }
                                }
                            ]
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    res_fb = registry.extract(fb_posts)
    assert res_fb.extractor_name == "facebook_export"
    assert res_fb.source_platform == "facebook"
    assert len(res_fb.sub_items) == 1
    assert "—" in res_fb.sub_items[0].chunks[0].text  # mojibake repaired!
    assert any(loc.country == "France" for loc in res_fb.sub_items[0].locations)
    assert any(t.value.lower() == "travel" for t in res_fb.sub_items[0].tags)

    # 2. Facebook Messenger Thread JSON
    fb_msg = tmp_path / "message_1.json"
    fb_msg.write_text(
        json.dumps(
            {
                "title": "Family Chat",
                "participants": [{"name": "Alex"}, {"name": "Sam"}],
                "messages": [
                    {
                        "sender_name": "Sam",
                        "timestamp_ms": 1700000000000,
                        "content": "Don\u00e2\u0080\u0099t forget dinner tonight!",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    res_msg = registry.extract(fb_msg)
    assert res_msg.extractor_name == "facebook_export"
    assert res_msg.content_type == "chat_log"
    assert "Don’t forget dinner tonight!" in res_msg.chunks[0].text
    assert any(t.tag_type == "person" and t.value == "Sam" for t in res_msg.tags)

    # 3. X / Twitter Archive tweets.js
    tw_file = tmp_path / "tweets.js"
    tw_file.write_text(
        'window.YTD.tweets.part0 = '
        + json.dumps(
            [
                {
                    "tweet": {
                        "id_str": "1234567890",
                        "created_at": "Wed Oct 10 20:19:24 +0000 2018",
                        "full_text": "Exploring Kyoto temples with @sam_travels #japan #autumn",
                        "entities": {
                            "hashtags": [{"text": "japan"}],
                            "user_mentions": [{"screen_name": "sam_travels"}],
                        },
                    }
                }
            ]
        ),
        encoding="utf-8",
    )
    res_tw = registry.extract(tw_file)
    assert res_tw.extractor_name == "twitter_export"
    assert res_tw.source_platform == "twitter"
    assert len(res_tw.sub_items) == 1
    assert res_tw.sub_items[0].dates[0].date_value.startswith("2018-10-10")
    assert any(t.tag_type == "person" and t.value == "@sam_travels" for t in res_tw.sub_items[0].tags)


def test_whisper_transcription_ocr_and_obsidian_json_exports(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "Media").mkdir(parents=True)
    (vault / "Health").mkdir(parents=True)

    # Create a dummy audio file + scanned (blank) PDF + restricted finance note
    audio_file = vault / "Media" / "voice_memo_2024.mp3"
    audio_file.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00mockmp3bytes")

    from pypdf import PdfWriter

    pdf_file = vault / "Health" / "scanned_clinic_receipt.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with pdf_file.open("wb") as fh:
        writer.write(fh)

    note_file = vault / "Health" / "annual_summary.md"
    note_file.write_text("# Annual Checkup\nAll biomarkers normal in 2024.\n", encoding="utf-8")

    def _mock_transcribe(_path: Path) -> list[dict]:
        return [
            {"start_sec": 0.0, "end_sec": 12.5, "text": "Remember to book the Kyoto autumn train tickets."},
            {"start_sec": 12.5, "end_sec": 26.0, "text": "Also review the blood panel notes from Kaiser."},
        ]

    def _mock_ocr(_path: Path) -> list[tuple[int, str]]:
        return [(1, "Clinic Dental Receipt — Total Paid $185 on 2024-03-10")]

    app = create_app(
        data_dir=tmp_path / "data",
        transcribe_override=_mock_transcribe,
        ocr_override=_mock_ocr,
    )

    with TestClient(app) as client:
        status = client.get("/api/system/status").json()
        assert status["phase"] == 4
        assert status["version"] == "0.4.0"

        prev = client.post("/api/sources/preview", json={"root_path": str(vault)}, headers=HEADERS).json()
        created = client.post(
            "/api/sources",
            json={
                "name": "Phase4 Vault",
                "root_path": str(vault),
                "folder_domain_map": prev["proposed_folder_domain_map"],
                "auto_scan": True,
            },
            headers=HEADERS,
        ).json()
        assert _wait_job(client, created["job"]["id"])["status"] == "completed"

        # Verify enrichment counts detect the untranscribed audio + scanned PDF needing OCR
        en_before = client.get("/api/enrichment/status").json()
        assert en_before["counts"]["untranscribed_media"] == 1
        assert en_before["counts"]["pdfs_needing_ocr"] == 1

        # Add a manual note to the audio item to verify enrichment preserves manual annotations
        items_all = client.get("/api/items").json()["items"]
        audio_item = next(it for it in items_all if it["title"] == "voice_memo_2024")
        note_item = next(it for it in items_all if it["title"] == "annual_summary")

        client.patch(
            f"/api/items/{audio_item['id']}",
            json={"user_notes": "Recorded on my evening walk"},
            headers=HEADERS,
        )
        # Mark note_item as restricted to test default privacy exclusion in Obsidian export
        client.patch(
            f"/api/items/{note_item['id']}",
            json={"privacy_label": "restricted"},
            headers=HEADERS,
        )

        # 1. Run background Whisper transcription worker
        t_job = client.post("/api/enrichment/transcribe", json={"limit": 10}, headers=HEADERS).json()
        t_done = _wait_job(client, t_job["id"])
        assert t_done["status"] == "completed"
        assert t_done["payload"]["stats"]["transcribed"] == 1

        # Audio transcript should now be searchable via FTS5 & preserve manual user_notes!
        audio_det = client.get(f"/api/items/{audio_item['id']}").json()
        assert audio_det["user_notes"] == "Recorded on my evening walk"
        assert len(audio_det["chunks"]) >= 1
        assert audio_det["chunks"][0]["start_time_sec"] == 0.0
        assert "Kyoto autumn train" in audio_det["chunks"][0]["text"]
        assert client.get("/api/items", params={"q": "Kyoto autumn train"}).json()["total"] == 1

        # 2. Run background PDF OCR worker
        o_job = client.post("/api/enrichment/ocr", json={"limit": 10}, headers=HEADERS).json()
        o_done = _wait_job(client, o_job["id"])
        assert o_done["status"] == "completed"
        assert o_done["payload"]["stats"]["ocr_completed"] == 1
        assert client.get("/api/items", params={"q": "Dental Receipt"}).json()["total"] == 1

        en_after = client.get("/api/enrichment/status").json()
        assert en_after["counts"]["untranscribed_media"] == 0
        assert en_after["counts"]["pdfs_needing_ocr"] == 0

        # 3. Safety check: refusing to export into an indexed source vault!
        r_bad = client.post(
            "/api/export/obsidian",
            json={"target_dir": str(vault / "SubExport")},
            headers=HEADERS,
        )
        assert r_bad.status_code == 400
        assert "protected folder" in r_bad.json()["detail"].lower()

        # 4. Valid One-Way Obsidian Markdown export (restricted item excluded by default)
        out_dir = tmp_path / "obsidian_export"
        r_obs = client.post(
            "/api/export/obsidian",
            json={"target_dir": str(out_dir), "include_chunks": True, "include_restricted": False},
            headers=HEADERS,
        )
        assert r_obs.status_code == 200
        obs_res = r_obs.json()
        assert obs_res["files_written"] == 2  # audio + pdf; restricted annual_summary excluded!
        assert (out_dir / "_LifeScribe_Index.md").is_file()
        md_files = [p for p in out_dir.rglob("*.md") if p.name != "_LifeScribe_Index.md"]
        assert len(md_files) == 2
        combined_md = "\n".join(p.read_text(encoding="utf-8") for p in md_files)
        assert "Kyoto autumn train" in combined_md
        assert "Annual Checkup" not in combined_md

        # 5. Portable JSON archive export
        r_json = client.get("/api/export/json", params={"include_chunks": "true"})
        assert r_json.status_code == 200
        exported_bundle = r_json.json()
        assert exported_bundle["schema_version"] == "0.4.0"
        assert exported_bundle["total_items"] == 2
        assert len(exported_bundle["items"]) == 2


def test_optional_lan_token_authentication_middleware(tmp_path: Path) -> None:
    secret = "super-secret-lan-token-2026"
    app = create_app(data_dir=tmp_path / "data", lan_token=secret)

    with TestClient(app) as client:
        # 1. Auth status endpoint is publicly reachable and reports lan_auth_enabled=True
        st0 = client.get("/api/auth/status").json()
        assert st0 == {"lan_auth_enabled": True, "authenticated": False}

        # 2. Unauthenticated API calls are blocked with 401
        r_blocked = client.get("/api/system/status")
        assert r_blocked.status_code == 401
        assert r_blocked.json()["auth_required"] is True

        # 3. Bearer token works directly
        r_bearer = client.get("/api/system/status", headers={"Authorization": f"Bearer {secret}"})
        assert r_bearer.status_code == 200
        assert r_bearer.json()["lan_auth_enabled"] is True

        # 4. Wrong login token returns 401
        r_bad_login = client.post("/api/auth/login", json={"token": "wrong-token"}, headers=HEADERS)
        assert r_bad_login.status_code == 401

        # 5. Correct login sets HttpOnly cookie and unlocks session
        r_login = client.post("/api/auth/login", json={"token": secret}, headers=HEADERS)
        assert r_login.status_code == 200
        assert r_login.json()["authenticated"] is True
        assert client.get("/api/system/status").status_code == 200

        # 6. Logout clears cookie and re-locks API
        r_logout = client.post("/api/auth/logout", headers=HEADERS)
        assert r_logout.status_code == 200
        assert client.get("/api/system/status").status_code == 401


def test_heic_embedded_xmp_head_and_tail_and_image_ocr(tmp_path: Path) -> None:
    # 1. HEIC with embedded XMP at the tail (> 512 KB) — Pillow cannot open raw HEIC bytes,
    #    so the raw fallback outside Image.open() must extract MWG-RS faces, keywords, date, and GPS!
    xmp_packet = (
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        b'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        b'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        b'xmlns:exif="http://ns.adobe.com/exif/1.0/" '
        b'xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/">'
        b'<rdf:Description xmp:CreateDate="2023-07-04T15:30:00" '
        b'exif:GPSLatitude="35,41.37N" exif:GPSLongitude="139,41.50E">'
        b"<dc:subject><rdf:Bag><rdf:li>Shibuya</rdf:li><rdf:li>Summer</rdf:li></rdf:Bag></dc:subject>"
        b"<mwg-rs:Regions><rdf:Description><mwg-rs:RegionList><rdf:Bag>"
        b'<rdf:li mwg-rs:Name="Alex Kim" mwg-rs:Type="Face"/>'
        b"</rdf:Bag></mwg-rs:RegionList></rdf:Description></mwg-rs:Regions>"
        b"</rdf:Description></rdf:RDF></x:xmpmeta>"
    )
    heic_file = tmp_path / "iphone_tail_xmp.heic"
    heic_file.write_bytes(b"\x00\x00\x00\x18ftypheic" + (b"\x00" * (600 * 1024)) + xmp_packet)

    res_heic = ExtractorRegistry().extract(heic_file, use_exiftool=False)
    assert res_heic.extractor_name == "photo_metadata"
    assert res_heic.primary_date == "2023-07-04T15:30:00"
    assert any(t.tag_type == "person" and t.value == "Alex Kim" for t in res_heic.tags)
    assert any(t.tag_type == "keyword" and t.value == "Shibuya" for t in res_heic.tags)
    assert any(loc.country == "Japan" for loc in res_heic.locations)

    # 2. Standalone Image OCR preserves Metadata chunk + user_notes & indexes text into FTS5
    from PIL import Image

    vault = tmp_path / "img_vault"
    vault.mkdir()
    receipt_img = vault / "grocery_receipt.png"
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(receipt_img)

    app = create_app(
        data_dir=tmp_path / "img_data",
        ocr_override=lambda _p: [(1, "Trader Joe's Organic Espresso Beans $11.99")],
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/sources",
            json={"name": "Receipts", "root_path": str(vault), "auto_scan": True},
            headers=HEADERS,
        ).json()
        assert _wait_job(client, created["job"]["id"])["status"] == "completed"

        st0 = client.get("/api/enrichment/status").json()
        assert st0["counts"]["images_without_ocr"] == 1

        img_item = client.get("/api/items").json()["items"][0]
        client.patch(
            f"/api/items/{img_item['id']}",
            json={"user_notes": "Weekly coffee restock"},
            headers=HEADERS,
        )

        ocr_job = client.post(
            "/api/enrichment/ocr",
            json={"target": "images", "limit": 10},
            headers=HEADERS,
        ).json()
        ocr_done = _wait_job(client, ocr_job["id"])
        assert ocr_done["status"] == "completed"
        assert ocr_done["payload"]["stats"]["ocr_completed"] == 1

        det = client.get(f"/api/items/{img_item['id']}").json()
        assert det["user_notes"] == "Weekly coffee restock"
        locators = [c["locator"] for c in det["chunks"]]
        assert "Metadata" in locators
        assert any("Image OCR" in loc for loc in locators)
        assert client.get("/api/items", params={"q": "Organic Espresso Beans"}).json()["total"] == 1
        assert client.get("/api/enrichment/status").json()["counts"]["images_without_ocr"] == 0


def test_multiple_saved_llm_providers_and_in_chat_model_switcher(tmp_path: Path) -> None:
    import httpx

    seen_requests: list[tuple[str, str]] = []

    def _mock_transport(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            if ":11434" in str(request.url):
                return httpx.Response(200, json={"data": [{"id": "qwen2.5:14b"}, {"id": "llama3.1:8b"}]})
            return httpx.Response(200, json={"data": [{"id": "gemma-3-27b"}]})
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append((str(request.url), str(body.get("model"))))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": f"Answered via {body.get('model')} [S1]."},
                        "finish_reason": "stop",
                    }
                ]
            },
        )

    vault = tmp_path / "chat_vault"
    vault.mkdir()
    (vault / "note.md").write_text("# Coffee Journal\nBrewed Ethiopian pour-over in Seattle.\n", encoding="utf-8")

    app = create_app(data_dir=tmp_path / "chat_data", llm_transport=httpx.MockTransport(_mock_transport))
    with TestClient(app) as client:
        created = client.post(
            "/api/sources",
            json={"name": "Notes", "root_path": str(vault), "auto_scan": True},
            headers=HEADERS,
        ).json()
        assert _wait_job(client, created["job"]["id"])["status"] == "completed"

        # 1. Save two separate LLM providers
        p1 = client.post(
            "/api/llm/providers",
            json={
                "display_name": "Local Ollama",
                "provider": "ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5:14b",
                "enable_tool_calling": False,
                "set_active": True,
            },
            headers=HEADERS,
        ).json()
        p2 = client.post(
            "/api/llm/providers",
            json={
                "display_name": "LM Studio Desktop",
                "provider": "lmstudio",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "gemma-3-27b",
                "enable_tool_calling": False,
                "set_active": False,
            },
            headers=HEADERS,
        ).json()

        listed = client.get("/api/llm/providers").json()
        assert len(listed["providers"]) == 2
        assert listed["active_provider_id"] == p1["id"]

        # 2. Live /models probe for both providers
        probe1 = client.get(f"/api/llm/providers/{p1['id']}/models").json()
        assert probe1["online"] is True
        assert "llama3.1:8b" in probe1["models"]
        probe2 = client.get(f"/api/llm/providers/{p2['id']}/models").json()
        assert probe2["online"] is True
        assert probe2["models"] == ["gemma-3-27b"]

        # 3. Per-turn in-chat switcher: override to provider 2 without changing default!
        r_p2 = client.post(
            "/api/chat/send",
            json={"message": "Ethiopian coffee", "provider_id": p2["id"], "model": "gemma-3-27b"},
            headers=HEADERS,
        )
        assert r_p2.status_code == 200
        assert seen_requests[-1][0].startswith("http://127.0.0.1:1234/v1/")
        assert seen_requests[-1][1] == "gemma-3-27b"

        # 4. Per-turn in-chat switcher: force Evidence-Only ('none') -> ZERO LLM calls!
        before_count = len(seen_requests)
        r_none = client.post(
            "/api/chat/send",
            json={"message": "Ethiopian coffee", "provider_id": "none"},
            headers=HEADERS,
        )
        assert r_none.status_code == 200
        assert "evidence_only" in r_none.text
        assert len(seen_requests) == before_count

        # 5. Activate provider 2 & delete provider 1
        act = client.post(f"/api/llm/providers/{p2['id']}/activate", json={}, headers=HEADERS).json()
        assert act["active_provider_id"] == p2["id"]
        assert client.delete(f"/api/llm/providers/{p1['id']}", headers=HEADERS).status_code == 200
        assert len(client.get("/api/llm/providers").json()["providers"]) == 1

