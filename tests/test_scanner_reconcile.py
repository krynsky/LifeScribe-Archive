"""Tests for reference-in-place scanning, move relinking, in-place updates preserving manual annotations, and offline/missing recovery."""

from __future__ import annotations

import os
import time
from pathlib import Path

from lifescribe.classify.rules import preview_folder
from lifescribe.config import resolve_storage_config
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.ingest.scanner import ScanManager


def test_scan_skip_update_move_missing_and_offline_reconciliation(
    synthetic_vault: Path, tmp_path: Path
) -> None:
    data_dir = tmp_path / "app_data"
    storage = resolve_storage_config(explicit_data_dir=data_dir)
    storage.ensure_layout()
    db = Database(storage.db_path)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    scanner = ScanManager(storage, db)

    try:
        # 1. Preview & create source with proposed folder-to-domain map
        preview = preview_folder(synthetic_vault)
        assert preview["proposed_folder_domain_map"]["Health"] == "Health"
        assert preview["proposed_folder_domain_map"]["Finance"] == "Finance"
        assert preview["proposed_folder_domain_map"]["Websites"] == "Websites"

        source = sources_repo.create(
            name="Synthetic Vault",
            root_path=str(synthetic_vault),
            folder_domain_map=preview["proposed_folder_domain_map"],
            default_tags=["vault-test"],
        )

        # 2. Initial scan
        job1 = scanner.scan_source_sync(source["id"])
        assert job1["status"] == "completed"
        p1 = job1["payload"]
        assert p1["added"] == 14  # 14 real files (2 sidecars .xmp & .srt attached to photo/video, not duplicated!)
        assert p1["sub_items"] == 2  # 2 WordPress child posts
        assert p1["skipped"] == 0

        # Ensure .xmp and .srt sidecars were NOT indexed as standalone items
        all_res = items_repo.search_items(limit=100)
        paths = [it["canonical_path"] for it in all_res["items"]]
        assert not any(p.endswith(".xmp") or p.endswith(".srt") for p in paths)

        # 3. Re-scan unchanged -> skips everything instantly
        job2 = scanner.scan_source_sync(source["id"])
        assert job2["payload"]["skipped"] == 14
        assert job2["payload"]["added"] == 0
        assert job2["payload"]["updated"] == 0

        # 4. Add manual annotations + manual domain lock to a Misc note, then update file in place
        note_path = (synthetic_vault / "Misc" / "random_note.md").resolve()
        note_item = items_repo.get_by_source_and_path(source["id"], str(note_path))
        assert note_item is not None
        items_repo.update_manual_annotations(
            note_item["id"],
            domain="Knowledge",
            privacy_label="shareable",
            user_notes="Important carpentry plan from 2024",
            manual_tags=[{"tag_type": "topic", "value": "woodworking"}],
        )

        # Modify file content & ensure mtime bumps
        time.sleep(0.05)
        note_path.write_text("# Idea\nBuild a walnut woodworking bench with dovetail joints.", encoding="utf-8")
        os.utime(note_path, (time.time() + 2, time.time() + 2))

        job3 = scanner.scan_source_sync(source["id"])
        assert job3["payload"]["updated"] == 1
        assert job3["payload"]["added"] == 0

        updated_detail = items_repo.get_detail(note_item["id"])
        assert updated_detail is not None
        assert updated_detail["domain"] == "Knowledge"  # manual domain preserved!
        assert updated_detail["domain_source"] == "manual"
        assert updated_detail["privacy_label"] == "shareable"
        assert updated_detail["user_notes"] == "Important carpentry plan from 2024"
        assert any(t["value"] == "woodworking" and t["source"] == "manual" for t in updated_detail["tags"])
        assert any("dovetail" in c["text"] for c in updated_detail["chunks"])

        # 5. Move / rename file -> relinks same item_id, zero duplicates, records path history!
        moved_path = (synthetic_vault / "Work" / "carpentry_plan_renamed.md").resolve()
        note_path.rename(moved_path)

        job4 = scanner.scan_source_sync(source["id"])
        assert job4["payload"]["moved"] == 1
        assert job4["payload"]["added"] == 0
        assert job4["payload"]["missing"] == 0

        relinked = items_repo.get_detail(note_item["id"])
        assert relinked is not None
        assert relinked["canonical_path"] == str(moved_path)
        assert relinked["availability"] == "available"
        assert relinked["user_notes"] == "Important carpentry plan from 2024"
        assert len(relinked["paths"]) == 2
        curr_paths = [p for p in relinked["paths"] if p["is_current"] == 1]
        old_paths = [p for p in relinked["paths"] if p["is_current"] == 0]
        assert len(curr_paths) == 1 and curr_paths[0]["path"] == str(moved_path)
        assert len(old_paths) == 1 and old_paths[0]["path"] == str(note_path)

        # 6. Delete a file under keep_missing policy -> marked 'missing', NEVER silently deleted!
        sources_repo.update(source["id"], delete_policy="keep_missing")
        reunion_path = (synthetic_vault / "Communication" / "reunion_email.eml").resolve()
        reunion_item = items_repo.get_by_source_and_path(source["id"], str(reunion_path))
        assert reunion_item is not None
        reunion_path.unlink()

        job5 = scanner.scan_source_sync(source["id"])
        assert job5["payload"]["missing"] == 1
        assert job5["payload"]["deleted"] == 0
        missing_detail = items_repo.get_detail(reunion_item["id"])
        assert missing_detail is not None
        assert missing_detail["availability"] == "missing"

        # 6b. Switch back to default auto_delete policy and delete another file -> imported data immediately purged!
        sources_repo.update(source["id"], delete_policy="auto_delete")
        bookmark_path = next((synthetic_vault / "Bookmarks").iterdir()).resolve()
        bookmark_item = items_repo.get_by_source_and_path(source["id"], str(bookmark_path))
        assert bookmark_item is not None
        bookmark_path.unlink()

        job5b = scanner.scan_source_sync(source["id"])
        assert job5b["payload"]["deleted"] == 1
        assert items_repo.get_detail(bookmark_item["id"]) is None

        # 7. Unplugged drive / unreachable root -> marked 'offline', then recovers when root returns!
        parked_root = tmp_path / "vault_unmounted"
        synthetic_vault.rename(parked_root)

        job6 = scanner.scan_source_sync(source["id"])
        assert job6["payload"]["offline_root"] is True
        assert job6["payload"]["offline"] > 0
        offline_check = items_repo.get_detail(note_item["id"])
        assert offline_check is not None
        assert offline_check["availability"] == "offline"

        # Mount drive back
        parked_root.rename(synthetic_vault)
        job7 = scanner.scan_source_sync(source["id"])
        assert job7["payload"]["offline_root"] is False
        recovered = items_repo.get_detail(note_item["id"])
        assert recovered is not None
        assert recovered["availability"] == "available"
    finally:
        scanner.close()
