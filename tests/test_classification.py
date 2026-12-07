"""Tests for import-time classification, saved rules preview/apply, manual lock protection, and bulk triage."""

from __future__ import annotations

from pathlib import Path

from lifescribe.classify.rules import apply_rule, preview_folder, preview_rule
from lifescribe.config import resolve_storage_config
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.db.repositories.rules import RulesRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.ingest.scanner import ScanManager


def test_folder_mapping_signatures_saved_rules_and_manual_lock(synthetic_vault: Path, tmp_path: Path) -> None:
    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    rules_repo = RulesRepository(db)
    scanner = ScanManager(storage, db)

    try:
        preview = preview_folder(synthetic_vault)
        source = sources_repo.create(
            name="Vault",
            root_path=str(synthetic_vault),
            folder_domain_map=preview["proposed_folder_domain_map"],
        )
        scanner.scan_source_sync(source["id"])

        # Verify Layer A folder-rule & signature classifications
        kaiser_docx = items_repo.get_by_source_and_path(
            source["id"], str((synthetic_vault / "Health" / "kaiser_checkup_2024.docx").resolve())
        )
        assert kaiser_docx is not None
        assert kaiser_docx["domain"] == "Health"
        assert kaiser_docx["domain_source"] == "folder_rule"
        assert kaiser_docx["source_platform"] == "kaiser"

        misc_kaiser = items_repo.get_by_source_and_path(
            source["id"], str((synthetic_vault / "Misc" / "kaiser_dental_invoice.txt").resolve())
        )
        assert misc_kaiser is not None
        assert misc_kaiser["domain"] == "Misc"  # folder_map assigned Misc

        # Layer B: Create a saved rule to move Kaiser items out of Misc -> Health + add 'dental' tag
        rule = rules_repo.create(
            name="Kaiser Dental Invoices",
            priority=10,
            conditions={"path_contains": "kaiser", "domain_in": ["Misc"], "text_matches": "dental"},
            actions={"set_domain": "Health", "add_tags": ["dental", "medical"], "set_privacy_label": "restricted"},
        )

        # Preview before applying
        prev = preview_rule(db, rule["conditions"])
        assert prev["match_count"] == 1
        assert prev["samples"][0]["id"] == misc_kaiser["id"]

        # Apply retroactively
        applied = apply_rule(db, rule, respect_manual=True)
        assert applied["matched"] == 1
        assert applied["updated"] == 1

        refreshed = items_repo.get_detail(misc_kaiser["id"])
        assert refreshed is not None
        assert refreshed["domain"] == "Health"
        assert refreshed["domain_source"] == "custom_rule"
        assert refreshed["privacy_label"] == "restricted"
        assert {"dental", "medical"}.issubset({t["normalized_value"] for t in refreshed["tags"]})

        # Manual triage lock must NOT be overwritten by a subsequent rule!
        note = items_repo.get_by_source_and_path(
            source["id"], str((synthetic_vault / "Misc" / "random_note.md").resolve())
        )
        assert note is not None
        updated_cnt = items_repo.bulk_triage(
            [note["id"]],
            domain="Work",
            add_tags=[{"tag_type": "keyword", "value": "priority"}],
        )
        assert updated_cnt == 1

        broad_rule = rules_repo.create(
            name="Catch-all MD to Knowledge",
            priority=50,
            conditions={"ext_in": [".md"]},
            actions={"set_domain": "Knowledge", "add_tags": ["markdown"]},
        )
        res_broad = apply_rule(db, broad_rule, respect_manual=True)
        assert res_broad["skipped_manual_domain"] == 1

        note_after = items_repo.get_detail(note["id"])
        assert note_after is not None
        assert note_after["domain"] == "Work"  # Protected by manual lock!
        assert note_after["domain_source"] == "manual"
        assert "markdown" in {t["normalized_value"] for t in note_after["tags"]}
    finally:
        scanner.close()
