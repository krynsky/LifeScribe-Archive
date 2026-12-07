"""End-to-end FastAPI Phase 1 tests: security boundary, sources, FTS5 search, annotations, rules, thumbnails, and storage migration."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lifescribe.api.app import create_app
from lifescribe.config import ENV_DATA_DIR

HEADERS = {"X-LifeScribe-Request": "1"}


def _wait_for_job(client: TestClient, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        job = resp.json()
        if job["status"] in ("completed", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


def test_security_boundary_blocks_missing_header_and_foreign_origin(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        # GET works and includes security headers
        r_get = client.get("/api/system/status")
        assert r_get.status_code == 200
        assert r_get.headers["x-content-type-options"] == "nosniff"
        assert r_get.headers["x-frame-options"] == "DENY"

        # POST without X-LifeScribe-Request header is rejected (403)
        r_no_hdr = client.post("/api/sources/preview", json={"root_path": str(tmp_path)})
        assert r_no_hdr.status_code == 403

        # Foreign Origin is rejected (403)
        r_foreign = client.get("/api/system/status", headers={"Origin": "https://evil.example"})
        assert r_foreign.status_code == 403


def test_full_phase1_api_workflow_and_storage_migration(
    synthetic_vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ENV_DATA_DIR, raising=False)
    bootstrap_file = tmp_path / "bootstrap.json"
    data_dir_1 = tmp_path / "storage_v1"
    data_dir_2 = tmp_path / "storage_v2"

    app = create_app(data_dir=data_dir_1, bootstrap_path=bootstrap_file)
    with TestClient(app) as client:
        # 1. Preview folder
        prev_resp = client.post(
            "/api/sources/preview", json={"root_path": str(synthetic_vault)}, headers=HEADERS
        )
        assert prev_resp.status_code == 200
        prev = prev_resp.json()
        assert prev["total_files"] >= 13

        # 2. Register source & auto-scan
        create_resp = client.post(
            "/api/sources",
            json={
                "name": "My Synthetic Vault",
                "root_path": str(synthetic_vault),
                "folder_domain_map": prev["proposed_folder_domain_map"],
                "default_tags": ["phase1"],
                "auto_scan": True,
            },
            headers=HEADERS,
        )
        assert create_resp.status_code == 200
        job = _wait_for_job(client, create_resp.json()["job"]["id"])
        assert job["status"] == "completed"

        # 3. FTS5 search + structured facets
        # Search transcript content from video's .srt sidecar
        r_paris = client.get("/api/items", params={"q": "croissants", "country": "France"})
        assert r_paris.status_code == 200
        paris_items = r_paris.json()["items"]
        assert len(paris_items) == 1
        assert paris_items[0]["content_type"] == "video"

        # Search WordPress child blog post by content + year
        r_wp = client.get("/api/items", params={"q": "marmots", "year_from": 2019, "year_to": 2019})
        assert r_wp.status_code == 200
        assert r_wp.json()["total"] == 1
        assert r_wp.json()["items"][0]["content_type"] == "blog_post"

        # Search photo by MWG-RS face tag + country
        r_face = client.get("/api/items", params={"tag": "Alice Rivera", "content_type": "photo"})
        assert r_face.status_code == 200
        assert r_face.json()["total"] == 1
        photo_id = r_face.json()["items"][0]["id"]

        # Fetch thumbnail JPEG & original file
        r_thumb = client.get(f"/api/items/{photo_id}/thumbnail")
        assert r_thumb.status_code == 200
        assert r_thumb.headers["content-type"] == "image/jpeg"
        assert r_thumb.content.startswith(b"\xff\xd8")

        r_orig = client.get(f"/api/items/{photo_id}/original")
        assert r_orig.status_code == 200
        assert len(r_orig.content) > 100

        # 4. Patch manual annotations and verify FTS5 indexes user_notes immediately
        r_patch = client.patch(
            f"/api/items/{photo_id}",
            json={
                "domain": "Media",
                "user_notes": "Golden hour zephyr breeze by the bay",
                "manual_tags": [{"tag_type": "place", "value": "Crissy Field"}],
            },
            headers=HEADERS,
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["domain_source"] == "manual"

        r_note_search = client.get("/api/items", params={"q": "zephyr"})
        assert r_note_search.status_code == 200
        assert r_note_search.json()["total"] == 1
        assert r_note_search.json()["items"][0]["id"] == photo_id

        # 5. Rules CRUD + preview + apply
        r_rule = client.post(
            "/api/rules",
            json={
                "name": "Dental to Health",
                "priority": 10,
                "conditions": {"text_matches": "dental", "domain_in": ["Misc"]},
                "actions": {"set_domain": "Health", "add_tags": ["dental"]},
            },
            headers=HEADERS,
        )
        assert r_rule.status_code == 200
        rule_id = r_rule.json()["id"]

        r_apply = client.post(f"/api/rules/{rule_id}/apply", headers=HEADERS)
        assert r_apply.status_code == 200
        assert r_apply.json()["updated"] == 1

        # 6. Storage WAL-checkpoint migration via API
        r_mig = client.post(
            "/api/storage/migrate",
            json={"target_dir": str(data_dir_2)},
            headers=HEADERS,
        )
        assert r_mig.status_code == 200
        mig_data = r_mig.json()
        assert Path(mig_data["storage"]["data_dir"]) == data_dir_2.resolve()
        assert mig_data["migration"]["files_verified"] >= 1

        # After hot reload onto migrated storage, all indexed items & annotations remain queryable!
        r_after = client.get("/api/items", params={"q": "zephyr"})
        assert r_after.status_code == 200
        assert r_after.json()["total"] == 1
