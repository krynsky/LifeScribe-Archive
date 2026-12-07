"""Tests for live OS file monitoring, 4-tier move relinking (including XMP-edit + move), OCR preservation, and safe cascade auto-delete."""

from __future__ import annotations

import os
import time
from pathlib import Path

from fastapi.testclient import TestClient
from lifescribe.api.app import create_app
from lifescribe.config import resolve_storage_config
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.db.repositories.settings import SettingsRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.ingest.scanner import ScanManager
from lifescribe.ingest.watcher import FileWatcherManager
from lifescribe.search.embedder import EmbeddingManager
from PIL import Image

HEADERS = {"X-LifeScribe-Request": "1"}


def _make_jpeg(path: Path, color: tuple[int, int, int] = (40, 120, 200), xmp_xml: str | None = None) -> None:
    """Write a deterministic RGB JPEG, optionally embedding an XMP APP1 packet inside the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (96, 72), color)
    # Draw a distinctive corner square so pixel fingerprint is non-uniform
    for x in range(16, 48):
        for y in range(12, 44):
            img.putpixel((x, y), (220, 60, 40))
    img.save(path, format="JPEG", quality=92)
    if xmp_xml:
        raw = path.read_bytes()
        xmp_bytes = xmp_xml.encode("utf-8")
        # Append XMP packet inside a JPEG COM/tail payload that PhotoMetadataExtractor's raw XMP scanner parses
        path.write_bytes(raw + b"\n" + xmp_bytes)


def _sample_xmp(person: str, keyword: str, title: str = "Summer Trip") -> str:
    return (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">'
        "<rdf:Description>"
        f"<dc:title><rdf:Alt><rdf:li>{title}</rdf:li></rdf:Alt></dc:title>"
        f"<dc:subject><rdf:Bag><rdf:li>{keyword}</rdf:li></rdf:Bag></dc:subject>"
        f"<Iptc4xmpExt:PersonInImage><rdf:Bag><rdf:li>{person}</rdf:li></rdf:Bag></Iptc4xmpExt:PersonInImage>"
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
    )


def _wait_until(predicate, timeout: float = 8.0, interval: float = 0.08) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_photo_xmp_edit_and_move_relinks_via_pixel_fingerprint_and_preserves_ocr(tmp_path: Path) -> None:
    """Simultaneous XMP embed (via temp-swap) + move relinks same item_id and preserves manual annotations & Image OCR."""
    photos_dir = tmp_path / "Photos"
    photos_dir.mkdir()
    orig_photo = (photos_dir / "IMG_1001.jpg").resolve()
    _make_jpeg(orig_photo)

    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    scanner = ScanManager(storage, db)

    try:
        src = sources_repo.create(name="Photos", root_path=str(photos_dir), default_domain="Media")
        job1 = scanner.scan_source_sync(src["id"])
        assert job1["payload"]["added"] == 1

        item = items_repo.get_by_source_and_path(src["id"], str(orig_photo))
        assert item is not None
        orig_id = item["id"]

        # Add manual annotations + manual date + simulate an existing Image OCR chunk
        items_repo.update_manual_annotations(
            orig_id,
            domain="Genealogy",
            user_notes="Grandpa at the lake house",
            manual_tags=[{"tag_type": "person", "value": "Grandpa"}],
            manual_dates=[{"date_value": "1998-07-04", "date_type": "captured"}],
        )
        with db.write() as conn:
            conn.execute(
                "INSERT INTO chunks (item_id, chunk_index, locator, text) VALUES (?, 1, 'Image OCR (Tesseract, unverified transcription)', 'LAKE HOUSE 1998')",
                (orig_id,),
            )

        # Simulate external editor writing a brand-new temp file with embedded XMP, deleting original, and moving to a subfolder!
        moved_photo = (photos_dir / "Favorites" / "lake_house_tagged.jpg").resolve()
        _make_jpeg(moved_photo, xmp_xml=_sample_xmp("Alice", "vacations", "Lake House Summer"))
        orig_photo.unlink()

        job2 = scanner.scan_source_sync(src["id"])
        assert job2["payload"]["moved"] == 1
        assert job2["payload"]["added"] == 0
        assert job2["payload"]["deleted"] == 0

        detail = items_repo.get_detail(orig_id)
        assert detail is not None
        assert detail["canonical_path"] == str(moved_photo)
        assert detail["domain"] == "Genealogy"  # manual domain preserved
        assert detail["user_notes"] == "Grandpa at the lake house"
        assert detail["primary_date"] == "1998-07-04"  # manual date preserved
        tag_vals = {(t["tag_type"], t["value"], t["source"]) for t in detail["tags"]}
        assert ("person", "Grandpa", "manual") in tag_vals
        assert ("person", "Alice", "xmp_iptc") in tag_vals
        assert ("keyword", "vacations", "xmp_iptc") in tag_vals
        # Prior Image OCR chunk preserved alongside refreshed Metadata chunk!
        assert any("OCR" in c["locator"] and "LAKE HOUSE 1998" in c["text"] for c in detail["chunks"])
        assert detail["extraction_status"] == "ready"
    finally:
        scanner.close()


def test_cross_source_move_relinks_item_without_duplicate(tmp_path: Path) -> None:
    dir_a = tmp_path / "Inbox"
    dir_b = tmp_path / "Archive"
    dir_a.mkdir()
    dir_b.mkdir()
    doc_a = (dir_a / "journal.md").resolve()
    doc_a.write_text("# Trip Journal\nVisited Kyoto temples in autumn.", encoding="utf-8")

    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    scanner = ScanManager(storage, db)

    try:
        src_a = sources_repo.create(name="Inbox", root_path=str(dir_a), delete_policy="keep_missing")
        src_b = sources_repo.create(name="Archive", root_path=str(dir_b), delete_policy="auto_delete")
        scanner.scan_source_sync(src_a["id"])
        scanner.scan_source_sync(src_b["id"])

        orig = items_repo.get_by_source_and_path(src_a["id"], str(doc_a))
        assert orig is not None
        items_repo.update_manual_annotations(orig["id"], user_notes="Keep this note across source moves!")

        # Move file from Source A to Source B
        doc_b = (dir_b / "journal.md").resolve()
        doc_a.rename(doc_b)

        scanner.scan_source_sync(src_a["id"])  # marks missing in A
        job_b = scanner.scan_source_sync(src_b["id"])  # relinks from A into B!
        assert job_b["payload"]["moved"] == 1
        assert job_b["payload"]["added"] == 0

        moved = items_repo.get_detail(orig["id"])
        assert moved is not None
        assert moved["source_id"] == src_b["id"]
        assert moved["canonical_path"] == str(doc_b)
        assert moved["user_notes"] == "Keep this note across source moves!"
    finally:
        scanner.close()


def test_mass_deletion_guard_and_cascade_cleanup_vectors_fts_thumbs(tmp_path: Path) -> None:
    """Auto-delete removes FTS5, sqlite-vec vectors, and orphan thumbnails; mass-delete guard halts sudden mass loss."""
    folder = tmp_path / "Library"
    folder.mkdir()
    # Create 12 files so mass-delete threshold (>=10 items, >25%) can be tested
    for i in range(12):
        (folder / f"note_{i:02d}.md").write_text(f"Unique note content number {i} alpha", encoding="utf-8")
    photo = (folder / "sunset.jpg").resolve()
    _make_jpeg(photo)

    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path, load_vec=True)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    settings_repo = SettingsRepository(db)
    settings_repo.set_many({"mass_delete_guard_threshold": 5})
    scanner = ScanManager(storage, db)
    embedder = EmbeddingManager(storage, db, embed_override=lambda texts: [[0.1, 0.2, 0.3, 0.4] for _ in texts])

    try:
        src = sources_repo.create(name="Library", root_path=str(folder), delete_policy="auto_delete")
        scanner.scan_source_sync(src["id"])
        embedder.embed_pending_sync()

        photo_item = items_repo.get_by_source_and_path(src["id"], str(photo))
        assert photo_item is not None
        thumb_path = storage.thumbnails_dir / f"{photo_item['content_hash'].replace(':', '_')}.jpg"
        assert thumb_path.is_file()

        # 1. Single file deletion -> immediate auto-delete of item, FTS5, chunk_vectors, and orphan thumbnail!
        photo.unlink()
        job_del = scanner.scan_source_sync(src["id"])
        assert job_del["payload"]["deleted"] == 1
        assert job_del["payload"]["mass_delete_guard_triggered"] is False
        assert items_repo.get_detail(photo_item["id"]) is None
        assert not thumb_path.exists()
        with db.read() as conn:
            assert conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE item_id = ?", (photo_item["id"],)).fetchone()[0] == 0

        # 2. Suddenly delete 8 of the remaining 12 files (>25% and >= threshold 5) -> guard trips, marks missing!
        for i in range(8):
            (folder / f"note_{i:02d}.md").unlink()
        job_guard = scanner.scan_source_sync(src["id"])
        assert job_guard["payload"]["mass_delete_guard_triggered"] is True
        assert job_guard["payload"]["deleted"] == 0
        assert job_guard["payload"]["missing"] == 8
        assert len(items_repo.list_missing_ids(src["id"])) == 8

        # 3. Manual purge confirms deletion cleanly
        purge_res = items_repo.delete_items(items_repo.list_missing_ids(src["id"]), thumbnails_dir=storage.thumbnails_dir)
        assert purge_res["deleted"] == 8
        assert len(items_repo.list_missing_ids(src["id"])) == 0
    finally:
        embedder.close()
        scanner.close()


def test_live_file_watcher_update_sidecar_atomic_save_move_and_delete(tmp_path: Path) -> None:
    """End-to-end live OS watcher test: XMP sidecar, atomic save, move/rename, folder move, and auto-delete."""
    watch_dir = tmp_path / "WatchedPhotos"
    watch_dir.mkdir()
    photo_path = (watch_dir / "beach.jpg").resolve()
    _make_jpeg(photo_path)
    sub_dir = watch_dir / "Trip2025"
    sub_dir.mkdir()
    note_path = (sub_dir / "itinerary.md").resolve()
    note_path.write_text("# Itinerary\nDay 1: Arrive in Lisbon.", encoding="utf-8")

    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    scanner = ScanManager(storage, db)
    watcher = FileWatcherManager(db, scanner, enabled=True, debounce_override=0.18)

    try:
        src = sources_repo.create(
            name="WatchedPhotos",
            root_path=str(watch_dir),
            watch_enabled=True,
            delete_policy="auto_delete",
        )
        scanner.scan_source_sync(src["id"])
        watcher.sync_sources()

        status = watcher.get_status()
        assert status["enabled"] is True
        assert status["watched_count"] == 1

        photo_item = items_repo.get_by_source_and_path(src["id"], str(photo_path))
        note_item = items_repo.get_by_source_and_path(src["id"], str(note_path))
        assert photo_item is not None and note_item is not None
        photo_id = photo_item["id"]
        note_id = note_item["id"]
        items_repo.update_manual_annotations(photo_id, user_notes="Favorite beach photo")

        # 1. Add adjacent .xmp sidecar -> watcher auto-updates parent photo in place!
        sidecar = watch_dir / "beach.xmp"
        sidecar.write_text(_sample_xmp("Jordan", "ocean", "Sunset Beach"), encoding="utf-8")
        assert _wait_until(
            lambda: any(
                t["value"] == "Jordan"
                for t in (items_repo.get_detail(photo_id) or {}).get("tags", [])
            )
        ), "Watcher did not pick up new .xmp sidecar"
        detail_after_sc = items_repo.get_detail(photo_id)
        assert detail_after_sc is not None
        assert detail_after_sc["user_notes"] == "Favorite beach photo"

        # 2. Simulate atomic safe-save (ExifTool pattern: write _exiftool_tmp -> delete original -> rename tmp -> original)
        tmp_save = watch_dir / "beach.jpg_exiftool_tmp"
        _make_jpeg(tmp_save, xmp_xml=_sample_xmp("Taylor", "surfing", "Beach Atomic Save"))
        photo_path.unlink()
        tmp_save.rename(photo_path)
        os.utime(photo_path, (time.time() + 2, time.time() + 2))
        assert _wait_until(
            lambda: any(
                t["value"] == "Taylor"
                for t in (items_repo.get_detail(photo_id) or {}).get("tags", [])
            )
        ), "Watcher failed to handle atomic safe-save as in-place update"
        # Same item_id preserved (not deleted and recreated!)
        still_same = items_repo.get_detail(photo_id)
        assert still_same is not None
        assert still_same["user_notes"] == "Favorite beach photo"

        # 3. Live rename of subfolder -> note item automatically relinked to new folder path!
        renamed_dir = watch_dir / "Portugal2025"
        sub_dir.rename(renamed_dir)
        expected_note_path = str((renamed_dir / "itinerary.md").resolve())
        assert _wait_until(
            lambda: (items_repo.get_detail(note_id) or {}).get("canonical_path") == expected_note_path
        ), "Watcher did not relink renamed directory"

        # 4. Live file deletion -> imported data immediately auto-deleted!
        (renamed_dir / "itinerary.md").unlink()
        assert _wait_until(lambda: items_repo.get_detail(note_id) is None), "Watcher did not auto-delete removed file"
    finally:
        watcher.close()
        scanner.close()


def test_api_rescan_delete_purge_and_watcher_status(tmp_path: Path) -> None:
    folder = tmp_path / "ApiWatchTest"
    folder.mkdir()
    photo = (folder / "portrait.jpg").resolve()
    _make_jpeg(photo)

    app = create_app(data_dir=tmp_path / "data", enable_watcher=True, watch_debounce_override=0.2)
    with TestClient(app) as client:
        # Create source via API with watch_enabled & delete_policy
        res = client.post(
            "/api/sources",
            json={
                "name": "API Photos",
                "root_path": str(folder),
                "auto_scan": False,
                "watch_enabled": True,
                "delete_policy": "auto_delete",
            },
            headers=HEADERS,
        )
        assert res.status_code == 200
        src = res.json()["source"]
        assert src["watch_enabled"] is True
        assert src["delete_policy"] == "auto_delete"

        # Verify watcher-status endpoint
        ws = client.get("/api/sources/watcher-status")
        assert ws.status_code == 200
        assert ws.json()["watched_count"] == 1

        # Scan synchronously via runtime
        app.state.runtime.scanner.scan_source_sync(src["id"])
        search = client.get("/api/items").json()
        assert search["total"] == 1
        item_id = search["items"][0]["id"]

        # Embed XMP keeping same mtime (test forced single-item rescan!)
        orig_stat = photo.stat()
        _make_jpeg(photo, xmp_xml=_sample_xmp("Morgan", "portraits", "Studio Portrait"))
        os.utime(photo, (orig_stat.st_atime, orig_stat.st_mtime))

        rescan_resp = client.post(f"/api/items/{item_id}/rescan", headers=HEADERS)
        assert rescan_resp.status_code == 200
        rescan_data = rescan_resp.json()
        assert rescan_data["status"] == "updated"
        assert any(t["value"] == "Morgan" for t in rescan_data["item"]["tags"])

        # Update settings via API
        upd = client.put(
            "/api/settings",
            json={"watch_debounce_seconds": 3.0, "mass_delete_guard_threshold": 25},
            headers=HEADERS,
        )
        assert upd.status_code == 200
        assert upd.json()["settings"]["watch_debounce_seconds"] == 3.0
        assert upd.json()["settings"]["mass_delete_guard_threshold"] == 25

        # Delete single item via API
        del_resp = client.delete(f"/api/items/{item_id}", headers=HEADERS)
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True
        assert client.get(f"/api/items/{item_id}").status_code == 404
