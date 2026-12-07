"""Edge-case tests: sidecar edit re-extraction, >64 MB composite hashing, managed uploads, and job cancellation."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lifescribe.api.app import create_app
from lifescribe.config import resolve_storage_config
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.ingest import scanner as scanner_mod
from lifescribe.ingest.scanner import ScanManager, compute_content_hash

from tests.conftest import create_synthetic_mp4_with_srt

HEADERS = {"X-LifeScribe-Request": "1"}


def test_composite_hash_for_large_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner_mod, "LARGE_FILE_THRESHOLD", 1024)
    monkeypatch.setattr(scanner_mod, "SAMPLE_SLICE_BYTES", 256)

    big = tmp_path / "home_video.mp4"
    big.write_bytes(b"A" * 512 + b"B" * 512 + b"C" * 512)
    h1 = compute_content_hash(big, sidecar_hash="abc123")
    assert h1.startswith("c:")
    h2 = compute_content_hash(big, sidecar_hash="xyz789")
    assert h1 != h2


def test_sidecar_edit_triggers_reextraction_preserving_manual_notes(tmp_path: Path) -> None:
    root = tmp_path / "videos"
    root.mkdir()
    vid = create_synthetic_mp4_with_srt(root / "clip.mp4")

    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    scanner = ScanManager(storage, db)
    try:
        src = sources_repo.create(name="Videos", root_path=str(root), default_domain="Media")
        j1 = scanner.scan_source_sync(src["id"])
        assert j1["payload"]["added"] == 1

        item = items_repo.get_by_source_and_path(src["id"], str(vid.resolve()))
        assert item is not None
        items_repo.update_manual_annotations(item["id"], user_notes="Keep this precious note")

        # Update adjacent .srt sidecar without touching .mp4 mtime
        srt_path = vid.with_suffix(".srt")
        srt_path.write_text(
            "1\n00:00:01,000 --> 00:00:08,000\nUpdated narration mentioning Montmartre artist square.\n",
            encoding="utf-8",
        )
        time.sleep(0.02)
        os.utime(srt_path, None)

        j2 = scanner.scan_source_sync(src["id"])
        assert j2["payload"]["updated"] == 1
        detail = items_repo.get_detail(item["id"])
        assert detail is not None
        assert detail["user_notes"] == "Keep this precious note"
        assert any("Montmartre" in c["text"] for c in detail["chunks"])
    finally:
        scanner.close()


def test_managed_upload_and_path_traversal_defense(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        resp = client.post(
            "/api/uploads",
            files=[("files", ("../../escape/note.txt", b"Uploaded note about kayaking in Big Sur", "text/plain"))],
            headers=HEADERS,
        )
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["uploaded_files"] == 1
        assert payload["source"]["mode"] == "managed_upload"
        # Wait for scan
        job_id = payload["job"]["id"]
        for _ in range(100):
            jr = client.get(f"/api/jobs/{job_id}").json()
            if jr["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert jr["status"] == "completed"

        # Ensure escaped file did NOT land outside uploads_dir
        assert not (tmp_path / "escape").exists()
        search = client.get("/api/items", params={"q": "kayaking"}).json()
        assert search["total"] == 1


def test_single_file_reference_source_and_custom_domains(tmp_path: Path) -> None:
    single_file = tmp_path / "family_recipe.md"
    single_file.write_text("# Sourdough\nFlour, water, salt, starter.", encoding="utf-8")

    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        # 1. Add custom Life Domain 'Family'
        r_dom = client.put(
            "/api/settings/domains",
            json={"domains": ["Family", "Health", "Work"]},
            headers=HEADERS,
        )
        assert r_dom.status_code == 200
        domains = r_dom.json()["domains"]
        assert "Family" in domains
        assert "Unclassified" in domains  # always preserved as fallback

        # 2. Preview single file
        r_prev = client.post(
            "/api/sources/preview",
            json={"root_path": str(single_file)},
            headers=HEADERS,
        )
        assert r_prev.status_code == 200
        prev = r_prev.json()
        assert prev["is_file"] is True
        assert prev["total_files"] == 1
        assert "Family" in prev["canonical_domains"]

        # 3. Register single file as reference-in-place source & scan
        r_create = client.post(
            "/api/sources",
            json={
                "name": "Sourdough Recipe",
                "root_path": str(single_file),
                "default_domain": "Family",
                "auto_scan": True,
                "delete_policy": "keep_missing",
            },
            headers=HEADERS,
        )
        assert r_create.status_code == 200
        job_id = r_create.json()["job"]["id"]
        for _ in range(100):
            jr = client.get(f"/api/jobs/{job_id}").json()
            if jr["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert jr["status"] == "completed"
        assert jr["payload"]["added"] == 1

        # 4. Search & download original for single-file source
        search = client.get("/api/items", params={"q": "Sourdough", "domain": "Family"}).json()
        assert search["total"] == 1
        item_id = search["items"][0]["id"]
        orig = client.get(f"/api/items/{item_id}/original")
        assert orig.status_code == 200
        assert b"Flour, water" in orig.content

        # 5. Rename domain 'Family' -> 'Household' and verify propagation to item + source
        r_ren = client.post(
            "/api/settings/domains/rename",
            json={"old_name": "Family", "new_name": "Household"},
            headers=HEADERS,
        )
        assert r_ren.status_code == 200
        ren = r_ren.json()
        assert ren["items_updated"] == 1
        assert ren["sources_updated"] == 1
        assert "Household" in ren["domains"]
        assert "Family" not in ren["domains"]

        item_after = client.get(f"/api/items/{item_id}").json()
        assert item_after["domain"] == "Household"

        # 6. Delete single file -> re-scan marks item 'missing'
        single_file.unlink()
        src_id = r_create.json()["source"]["id"]
        r_rescan = client.post(f"/api/sources/{src_id}/scan", headers=HEADERS).json()
        for _ in range(100):
            jr2 = client.get(f"/api/jobs/{r_rescan['id']}").json()
            if jr2["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert jr2["status"] == "completed"
        assert jr2["payload"]["missing"] == 1
        assert client.get(f"/api/items/{item_id}").json()["availability"] == "missing"


def test_settings_managed_tags_rename_merge_and_delete(tmp_path: Path) -> None:
    doc = tmp_path / "receipt.txt"
    doc.write_text("Receipt for 2024 tax filing.", encoding="utf-8")

    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        # 1. Add curated tags
        r_put = client.put(
            "/api/settings/tags",
            json={"tags": [{"tag_type": "keyword", "value": "taxes"}, {"tag_type": "keyword", "value": "receipt"}]},
            headers=HEADERS,
        )
        assert r_put.status_code == 200
        assert len(r_put.json()["managed_tags"]) == 2

        # 2. Index file with default tag 'taxes'
        r_src = client.post(
            "/api/sources",
            json={"name": "Receipt", "root_path": str(doc), "default_tags": ["taxes"], "auto_scan": True},
            headers=HEADERS,
        ).json()
        for _ in range(100):
            jr = client.get(f"/api/jobs/{r_src['job']['id']}").json()
            if jr["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert jr["status"] == "completed"

        # 3. Rename/merge 'taxes' -> 'tax' and verify propagation to item, source, and FTS5
        r_ren = client.post(
            "/api/settings/tags/rename",
            json={"old_value": "taxes", "new_value": "tax", "tag_type": "keyword"},
            headers=HEADERS,
        )
        assert r_ren.status_code == 200
        ren = r_ren.json()
        assert ren["items_updated"] == 1
        assert ren["sources_updated"] == 1
        assert any(t["value"] == "tax" for t in ren["managed_tags"])
        assert not any(t["value"] == "taxes" for t in ren["managed_tags"])

        # Search by renamed tag
        found = client.get("/api/items", params={"tag": "tax"}).json()
        assert found["total"] == 1

        # 4. Bulk merge & search/pagination check
        client.patch(
            f"/api/items/{found['items'][0]['id']}",
            json={
                "manual_tags": [
                    {"tag_type": "keyword", "value": "my-poetry"},
                    {"tag_type": "category", "value": "My Poetry"},
                ]
            },
            headers=HEADERS,
        )
        r_page = client.get("/api/settings/tags", params={"q": "poetry", "limit": 10}).json()
        assert r_page["used_total"] == 2

        r_merge = client.post(
            "/api/settings/tags/bulk-merge",
            json={
                "source_tags": [
                    {"tag_type": "keyword", "value": "my-poetry"},
                    {"tag_type": "category", "value": "My Poetry"},
                ],
                "target_value": "Poetry",
                "target_tag_type": "topic",
            },
            headers=HEADERS,
        )
        assert r_merge.status_code == 200
        assert r_merge.json()["merged_count"] == 2
        assert client.get("/api/items", params={"tag": "Poetry", "tag_type": "topic"}).json()["total"] == 1

        # 5. Delete 'tax' everywhere
        r_del = client.post(
            "/api/settings/tags/delete",
            json={"value": "tax", "tag_type": "keyword", "remove_from_items": True},
            headers=HEADERS,
        )
        assert r_del.status_code == 200
        assert r_del.json()["items_updated"] == 1
        assert client.get("/api/items", params={"tag": "tax"}).json()["total"] == 0


def test_local_fs_browser_endpoint_lists_folders_and_files(tmp_path: Path) -> None:
    sub = tmp_path / "Photos"
    sub.mkdir()
    sample = tmp_path / "notes.txt"
    sample.write_text("hello", encoding="utf-8")

    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        r_all = client.get("/api/system/fs", params={"path": str(tmp_path)})
        assert r_all.status_code == 200
        body = r_all.json()
        assert any(f["name"] == "Photos" for f in body["folders"])
        assert any(f["name"] == "notes.txt" for f in body["files"])

        r_dirs = client.get("/api/system/fs", params={"path": str(tmp_path), "folders_only": True})
        assert r_dirs.status_code == 200
        assert r_dirs.json()["files"] == []
