"""SQLite connection manager with WAL mode, optional sqlite-vec, and versioned SQL migrations."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from lifescribe.config import utc_now_iso

logger = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class Database:
    """Thread-safe SQLite database handle with WAL mode and migration runner."""

    def __init__(self, db_path: Path, load_vec: bool = True) -> None:
        self.db_path = Path(db_path)
        self.load_vec = load_vec
        self.vec_available = False
        self._write_lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.run_migrations()

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            isolation_level=None,  # explicit transactions via context manager
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        if self.load_vec:
            try:
                import sqlite_vec  # type: ignore[import-not-found]

                conn.enable_load_extension(True)
                sqlite_vec.load(conn)
                conn.enable_load_extension(False)
                self.vec_available = True
            except Exception:
                self.vec_available = False
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self._open()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self._write_lock:
            conn = self._open()
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def run_migrations(self) -> list[str]:
        """Apply all unapplied .sql files from migrations/ in lexical order."""
        applied_now: list[str] = []
        with self._write_lock:
            conn = self._open()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version TEXT PRIMARY KEY,
                        applied_at TEXT NOT NULL
                    )
                    """
                )
                already = {
                    row["version"]
                    for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
                }
                migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
                for sql_file in migration_files:
                    version = sql_file.stem
                    if version in already:
                        continue
                    sql = sql_file.read_text(encoding="utf-8")
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        # Execute statements individually so isolation_level=None stays transactional.
                        # Note: executescript auto-commits in Python sqlite3, so we run executescript
                        # after rolling back our explicit BEGIN, then record the version atomically.
                        conn.execute("ROLLBACK")
                        conn.executescript(sql)
                        conn.execute("BEGIN IMMEDIATE")
                        conn.execute(
                            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                            (version, utc_now_iso()),
                        )
                        conn.execute("COMMIT")
                        applied_now.append(version)
                        logger.info("Applied migration %s", version)
                    except BaseException:
                        if conn.in_transaction:
                            conn.execute("ROLLBACK")
                        raise
            finally:
                conn.close()
        return applied_now

    def applied_migrations(self) -> list[str]:
        with self.read() as conn:
            rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
            return [row["version"] for row in rows]

    def wal_checkpoint_truncate(self) -> tuple[int, int, int]:
        with self._write_lock:
            conn = self._open()
            try:
                row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                return (int(row[0]), int(row[1]), int(row[2])) if row else (0, 0, 0)
            finally:
                conn.close()
