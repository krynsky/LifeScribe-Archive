"""Configurable application data storage (data_dir), bootstrap pointer, and safe migration."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

ENV_DATA_DIR = "LIFESCRIBE_DATA_DIR"
ENV_BOOTSTRAP_FILE = "LIFESCRIBE_BOOTSTRAP_FILE"
WINDOWS_DEFAULT_DATA_DIR = Path(r"D:\My Data\App Data\LifeScribe Archive")
DB_FILENAME = "archive.sqlite3"
DATA_SUBDIRS = ("thumbnails", "uploads", "models", "exports", "logs")

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def get_bootstrap_path() -> Path:
    """Return OS-standard bootstrap pointer file path (overridable for tests)."""
    override = os.getenv(ENV_BOOTSTRAP_FILE)
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        appdata = os.getenv("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "LifeScribeArchive" / "bootstrap.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "LifeScribeArchive" / "bootstrap.json"
    xdg = os.getenv("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "lifescribe-archive" / "bootstrap.json"


def suggested_default_data_dir() -> Path:
    """Suggest the default user data directory for first-run setup."""
    if sys.platform == "win32":
        if WINDOWS_DEFAULT_DATA_DIR.parent.parent.exists():
            return WINDOWS_DEFAULT_DATA_DIR
        return Path.home() / "LifeScribe Archive Data"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "LifeScribeArchive" / "data"
    xdg_data = os.getenv("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / "lifescribe-archive"


def read_bootstrap_data_dir(bootstrap_path: Path | None = None) -> Path | None:
    """Read configured data_dir from bootstrap.json if present and valid."""
    bp = bootstrap_path or get_bootstrap_path()
    if not bp.is_file():
        return None
    try:
        payload = json.loads(bp.read_text(encoding="utf-8"))
        raw = payload.get("data_dir")
        if isinstance(raw, str) and raw.strip():
            return Path(raw).expanduser()
    except (OSError, json.JSONDecodeError, AttributeError):
        logger.warning("Could not parse bootstrap file at %s", bp)
    return None


def write_bootstrap_data_dir(data_dir: Path, bootstrap_path: Path | None = None) -> Path:
    """Persist data_dir pointer into bootstrap.json atomically."""
    bp = bootstrap_path or get_bootstrap_path()
    bp.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "data_dir": str(data_dir.resolve()),
        "updated_at": utc_now_iso(),
    }
    tmp = bp.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(bp)
    return bp


@dataclass(frozen=True)
class StorageConfig:
    data_dir: Path
    source: str  # "env" | "bootstrap" | "explicit" | "default"
    needs_setup: bool
    bootstrap_path: Path
    env_override: bool

    @property
    def db_path(self) -> Path:
        return self.data_dir / DB_FILENAME

    @property
    def thumbnails_dir(self) -> Path:
        return self.data_dir / "thumbnails"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_layout(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        for sub in DATA_SUBDIRS:
            (self.data_dir / sub).mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> dict[str, Any]:
        db_exists = self.db_path.is_file()
        db_size = self.db_path.stat().st_size if db_exists else 0
        subdirs_info: dict[str, dict[str, int]] = {}
        for sub in DATA_SUBDIRS:
            p = self.data_dir / sub
            if p.is_dir():
                files = [f for f in p.rglob("*") if f.is_file()]
                subdirs_info[sub] = {
                    "file_count": len(files),
                    "total_bytes": sum(f.stat().st_size for f in files),
                }
            else:
                subdirs_info[sub] = {"file_count": 0, "total_bytes": 0}
        return {
            "data_dir": str(self.data_dir),
            "db_path": str(self.db_path),
            "db_exists": db_exists,
            "db_size_bytes": db_size,
            "resolution_source": self.source,
            "needs_setup": self.needs_setup,
            "env_override": self.env_override,
            "env_var_name": ENV_DATA_DIR,
            "bootstrap_path": str(self.bootstrap_path),
            "suggested_default": str(suggested_default_data_dir()),
            "subdirs": subdirs_info,
        }


def resolve_storage_config(
    explicit_data_dir: Path | str | None = None,
    bootstrap_path: Path | None = None,
) -> StorageConfig:
    """Resolve active data_dir using ARCHITECTURE.md Section 3 precedence."""
    bp = bootstrap_path or get_bootstrap_path()
    if explicit_data_dir is not None:
        return StorageConfig(
            data_dir=Path(explicit_data_dir).expanduser().resolve(),
            source="explicit",
            needs_setup=False,
            bootstrap_path=bp,
            env_override=False,
        )

    env_val = os.getenv(ENV_DATA_DIR)
    if env_val and env_val.strip():
        return StorageConfig(
            data_dir=Path(env_val.strip()).expanduser().resolve(),
            source="env",
            needs_setup=False,
            bootstrap_path=bp,
            env_override=True,
        )

    boot_dir = read_bootstrap_data_dir(bp)
    if boot_dir is not None:
        return StorageConfig(
            data_dir=boot_dir.resolve(),
            source="bootstrap",
            needs_setup=False,
            bootstrap_path=bp,
            env_override=False,
        )

    default_dir = suggested_default_data_dir()
    return StorageConfig(
        data_dir=default_dir.resolve(),
        source="default",
        needs_setup=True,
        bootstrap_path=bp,
        env_override=False,
    )


def configure_logging(logs_dir: Path) -> None:
    """Attach a rotating structured file handler under <data_dir>/logs/."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "lifescribe.log"
    root_logger = logging.getLogger("lifescribe")
    root_logger.setLevel(logging.INFO)
    # Remove old RotatingFileHandlers so storage switches don't hold open handles to old dirs.
    for handler in list(root_logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            root_logger.removeHandler(handler)
            handler.close()
    handler = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    root_logger.addHandler(handler)


def close_file_loggers() -> None:
    root_logger = logging.getLogger("lifescribe")
    for handler in list(root_logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            root_logger.removeHandler(handler)
            handler.close()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def validate_compatible_database(db_path: Path) -> tuple[bool, str]:
    """Validate that an existing archive.sqlite3 is readable and matches LifeScribe schema."""
    if not db_path.exists():
        return True, "New database will be initialized."
    if not db_path.is_file():
        return False, f"{db_path} exists but is not a file."
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            quick = conn.execute("PRAGMA quick_check").fetchone()
            if not quick or quick[0] != "ok":
                return False, "SQLite integrity check failed."
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if not tables:
                return True, "Empty SQLite database ready for initialization."
            required = {"sources", "items", "chunks", "settings"}
            if not required.issubset(tables):
                missing = sorted(required - tables)
                return False, f"Incompatible SQLite database; missing tables: {', '.join(missing)}"
            return True, "Compatible LifeScribe Archive database."
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return False, f"Invalid SQLite database: {exc}"


def _paths_overlap(src: Path, dst: Path) -> bool:
    src_r = src.resolve()
    dst_r = dst.resolve()
    return src_r == dst_r or src_r in dst_r.parents or dst_r in src_r.parents


def switch_data_dir(
    target_dir: Path | str,
    bootstrap_path: Path | None = None,
    allow_env_override: bool = False,
) -> StorageConfig:
    """Mode 1: Switch to an existing (or brand-new empty) data directory."""
    if os.getenv(ENV_DATA_DIR) and not allow_env_override:
        raise ValueError(
            f"Storage location is currently overridden by environment variable {ENV_DATA_DIR}. "
            "Unset it to switch via Settings."
        )
    target = Path(target_dir).expanduser().resolve()
    if target.exists() and not target.is_dir():
        raise ValueError(f"Target path is not a directory: {target}")

    db_path = target / DB_FILENAME
    ok, reason = validate_compatible_database(db_path)
    if not ok:
        raise ValueError(reason)

    bp = bootstrap_path or get_bootstrap_path()
    new_cfg = StorageConfig(
        data_dir=target,
        source="bootstrap",
        needs_setup=False,
        bootstrap_path=bp,
        env_override=False,
    )
    new_cfg.ensure_layout()
    write_bootstrap_data_dir(target, bp)
    return new_cfg


def migrate_data_dir(
    current: StorageConfig,
    target_dir: Path | str,
    pause_workers: Callable[[], None] | None = None,
    resume_workers: Callable[[], None] | None = None,
    bootstrap_path: Path | None = None,
    allow_env_override: bool = False,
) -> tuple[StorageConfig, dict[str, Any]]:
    """Mode 2: Pause workers, WAL-checkpoint, copy data_dir, verify SHA-256 checksums, switch bootstrap."""
    if os.getenv(ENV_DATA_DIR) and not allow_env_override:
        raise ValueError(
            f"Storage location is currently overridden by environment variable {ENV_DATA_DIR}. "
            "Unset it to migrate via Settings."
        )

    src = current.data_dir.resolve()
    dst = Path(target_dir).expanduser().resolve()

    if _paths_overlap(src, dst):
        raise ValueError("Target directory must not be the same as, inside, or a parent of the current data directory.")
    if dst.exists():
        if not dst.is_dir():
            raise ValueError(f"Target path exists and is not a directory: {dst}")
        if (dst / DB_FILENAME).exists():
            raise ValueError(
                f"Target directory already contains {DB_FILENAME}. Use 'Switch to Existing Directory' instead."
            )

    if pause_workers:
        pause_workers()

    close_file_loggers()
    copied_files: list[dict[str, Any]] = []
    try:
        # 1. Checkpoint WAL so archive.sqlite3 is completely self-contained.
        if current.db_path.is_file():
            conn = sqlite3.connect(str(current.db_path), timeout=30.0)
            try:
                conn.execute("PRAGMA busy_timeout = 30000")
                row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                if row and row[0] != 0:
                    raise RuntimeError("Could not acquire exclusive WAL checkpoint lock; active connections remain.")
            finally:
                conn.close()

        # 2. Ensure target layout and copy database + subdirectories.
        dst.mkdir(parents=True, exist_ok=True)
        for sub in DATA_SUBDIRS:
            (dst / sub).mkdir(parents=True, exist_ok=True)

        files_to_copy: list[tuple[Path, Path]] = []
        if current.db_path.is_file():
            files_to_copy.append((current.db_path, dst / DB_FILENAME))

        for sub in DATA_SUBDIRS:
            sub_src = src / sub
            if sub_src.is_dir():
                for item in sub_src.rglob("*"):
                    if item.is_file():
                        rel = item.relative_to(src)
                        files_to_copy.append((item, dst / rel))

        total_bytes = 0
        for s_file, d_file in files_to_copy:
            d_file.parent.mkdir(parents=True, exist_ok=True)
            src_hash = _sha256_file(s_file)
            shutil.copy2(s_file, d_file)
            dst_hash = _sha256_file(d_file)
            if src_hash != dst_hash:
                raise RuntimeError(f"SHA-256 verification failed while migrating {s_file.name}")
            size = d_file.stat().st_size
            total_bytes += size
            copied_files.append(
                {
                    "relative_path": str(s_file.relative_to(src)).replace("\\", "/"),
                    "bytes": size,
                    "sha256": dst_hash,
                }
            )

        # 3. Validate copied SQLite database integrity.
        ok, reason = validate_compatible_database(dst / DB_FILENAME)
        if not ok:
            raise RuntimeError(f"Migrated database failed verification: {reason}")

        # 4. Update bootstrap.json pointer (leaving old directory intact).
        bp = bootstrap_path or current.bootstrap_path
        write_bootstrap_data_dir(dst, bp)
        new_cfg = StorageConfig(
            data_dir=dst,
            source="bootstrap",
            needs_setup=False,
            bootstrap_path=bp,
            env_override=False,
        )
        summary = {
            "source_dir": str(src),
            "target_dir": str(dst),
            "files_verified": len(copied_files),
            "total_bytes": total_bytes,
            "db_sha256": next(
                (f["sha256"] for f in copied_files if f["relative_path"] == DB_FILENAME),
                None,
            ),
            "old_copy_retained": True,
        }
        return new_cfg, summary
    finally:
        if resume_workers:
            resume_workers()
