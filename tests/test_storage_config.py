"""Tests for configurable data_dir resolution, bootstrap pointer, switching, and WAL-checkpoint migration."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from lifescribe.config import (
    ENV_DATA_DIR,
    migrate_data_dir,
    resolve_storage_config,
    switch_data_dir,
    write_bootstrap_data_dir,
)
from lifescribe.db.connection import Database
from lifescribe.db.repositories.sources import SourcesRepository


def test_resolution_precedence_env_over_bootstrap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bootstrap_file = tmp_path / "cfg" / "bootstrap.json"
    boot_dir = tmp_path / "from_bootstrap"
    env_dir = tmp_path / "from_env"

    write_bootstrap_data_dir(boot_dir, bootstrap_file)
    monkeypatch.delenv(ENV_DATA_DIR, raising=False)

    cfg_boot = resolve_storage_config(bootstrap_path=bootstrap_file)
    assert cfg_boot.data_dir == boot_dir.resolve()
    assert cfg_boot.source == "bootstrap"
    assert cfg_boot.needs_setup is False

    monkeypatch.setenv(ENV_DATA_DIR, str(env_dir))
    cfg_env = resolve_storage_config(bootstrap_path=bootstrap_file)
    assert cfg_env.data_dir == env_dir.resolve()
    assert cfg_env.source == "env"
    assert cfg_env.env_override is True


def test_first_run_needs_setup_when_unconfigured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_DATA_DIR, raising=False)
    missing_boot = tmp_path / "nonexistent" / "bootstrap.json"
    cfg = resolve_storage_config(bootstrap_path=missing_boot)
    assert cfg.source == "default"
    assert cfg.needs_setup is True


def test_switch_rejects_incompatible_sqlite_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_DATA_DIR, raising=False)
    bootstrap_file = tmp_path / "bootstrap.json"
    bad_dir = tmp_path / "bad_db_dir"
    bad_dir.mkdir()
    conn = sqlite3.connect(bad_dir / "archive.sqlite3")
    conn.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="Incompatible SQLite database"):
        switch_data_dir(bad_dir, bootstrap_path=bootstrap_file)


def test_wal_checkpoint_migration_and_sha256_verification(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_DATA_DIR, raising=False)
    bootstrap_file = tmp_path / "bootstrap.json"
    src_dir = tmp_path / "data_old"
    dst_dir = tmp_path / "data_new"

    cfg = switch_data_dir(src_dir, bootstrap_path=bootstrap_file)
    db = Database(cfg.db_path)
    src_repo = SourcesRepository(db)
    dummy_root = tmp_path / "sample_folder"
    dummy_root.mkdir()
    src_repo.create(name="Test Folder", root_path=str(dummy_root))
    (cfg.thumbnails_dir / "thumb_demo.jpg").write_bytes(b"\xff\xd8\xff\xe0demo")

    paused_called = False
    resumed_called = False

    def _pause() -> None:
        nonlocal paused_called
        paused_called = True

    def _resume() -> None:
        nonlocal resumed_called
        resumed_called = True

    new_cfg, summary = migrate_data_dir(
        cfg,
        dst_dir,
        pause_workers=_pause,
        resume_workers=_resume,
        bootstrap_path=bootstrap_file,
    )

    assert paused_called and resumed_called
    assert new_cfg.data_dir == dst_dir.resolve()
    assert summary["files_verified"] >= 2
    assert summary["db_sha256"]
    assert summary["old_copy_retained"] is True
    assert (src_dir / "archive.sqlite3").is_file()  # old copy left intact
    assert (dst_dir / "thumbnails" / "thumb_demo.jpg").read_bytes() == b"\xff\xd8\xff\xe0demo"

    # Bootstrap file updated to new location
    pointer = json.loads(bootstrap_file.read_text(encoding="utf-8"))
    assert Path(pointer["data_dir"]) == dst_dir.resolve()

    # Migrated DB contains the exact source row
    migrated_db = Database(new_cfg.db_path)
    migrated_sources = SourcesRepository(migrated_db).list_sources()
    assert len(migrated_sources) == 1
    assert migrated_sources[0]["name"] == "Test Folder"
