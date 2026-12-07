"""Live OS filesystem watcher with atomic-save debouncing, move coalescing, and serialized scanner dispatch."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database
from lifescribe.db.repositories.settings import SettingsRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.ingest.scanner import SIDECAR_EXTENSIONS, ScanManager

logger = logging.getLogger(__name__)

_IGNORED_SUFFIXES = (
    "_exiftool_tmp",
    ".tmp",
    ".temp",
    ".part",
    ".crdownload",
    ".download",
    ".swp",
    ".swo",
    ".bak~",
    "~",
)
_IGNORED_PREFIXES = ("~$", ".~")
_IGNORED_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}


def is_ignored_watch_path(path: Path, root: Path, *, include_hidden: bool = False) -> bool:
    """Return True for editor temporary files, OS junk files, or hidden files when excluded."""
    name = path.name
    low = name.lower()
    if low in _IGNORED_NAMES:
        return True
    if any(low.endswith(sfx) for sfx in _IGNORED_SUFFIXES):
        return True
    if any(name.startswith(pfx) for pfx in _IGNORED_PREFIXES):
        return True
    if not include_hidden:
        try:
            rel = path.resolve().relative_to(root.resolve())
            if any(part.startswith(".") for part in rel.parts):
                return True
        except ValueError:
            if name.startswith("."):
                return True
    return False


@dataclass
class _SourcePendingBatch:
    changed: set[str] = field(default_factory=set)
    deleted: set[str] = field(default_factory=set)
    moved: list[tuple[str, str]] = field(default_factory=list)
    timer: threading.Timer | None = None


class _SourceEventHandler(FileSystemEventHandler):
    """Forwards filtered OS events for a single source into FileWatcherManager's debouncer."""

    def __init__(
        self,
        manager: FileWatcherManager,
        source_id: str,
        root_path: Path,
        *,
        single_file_target: Path | None = None,
    ) -> None:
        super().__init__()
        self.manager = manager
        self.source_id = source_id
        self.root_path = root_path.resolve()
        self.single_file_target = single_file_target.resolve() if single_file_target else None

    def _matches_single_file(self, path: Path) -> bool:
        if self.single_file_target is None:
            return True
        rp = path.resolve()
        if rp == self.single_file_target:
            return True
        # Also allow adjacent sidecars for the single watched file (e.g. photo.xmp or photo.jpg.xmp)
        if rp.parent == self.single_file_target.parent and rp.suffix.lower() in SIDECAR_EXTENSIONS:
            target_name = self.single_file_target.name.lower()
            target_stem = self.single_file_target.stem.lower()
            rp_name = rp.name.lower()
            if rp_name.startswith(target_name + ".") or rp.stem.lower() == target_stem or rp_name == f"{target_stem}.transcript.txt":
                return True
        return False

    def _ignored(self, path: Path, include_hidden: bool) -> bool:
        if not self._matches_single_file(path):
            return True
        return is_ignored_watch_path(path, self.root_path, include_hidden=include_hidden)

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        p = Path(str(event.src_path))
        if self._ignored(p, self.manager.include_hidden):
            return
        self.manager._record_changed(self.source_id, str(p.resolve()))

    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        p = Path(str(event.src_path))
        if self._ignored(p, self.manager.include_hidden):
            return
        self.manager._record_changed(self.source_id, str(p.resolve()))

    def on_deleted(self, event: FileSystemEvent) -> None:
        p = Path(str(event.src_path))
        if self._ignored(p, self.manager.include_hidden):
            return
        self.manager._record_deleted(self.source_id, str(p.resolve()))

    def on_moved(self, event: FileSystemEvent) -> None:
        src = Path(str(event.src_path))
        dest = Path(str(event.dest_path))
        include_hidden = self.manager.include_hidden
        src_ignored = self._ignored(src, include_hidden)
        dest_ignored = self._ignored(dest, include_hidden)

        if src_ignored and dest_ignored:
            return
        if src_ignored and not dest_ignored:
            # Atomic safe-save: temp file renamed over real file -> treat as in-place update!
            if not event.is_directory:
                self.manager._record_changed(self.source_id, str(dest.resolve()))
            return
        if not src_ignored and dest_ignored:
            # Real file moved to temp/hidden/outside single-file scope -> treat as deletion
            self.manager._record_deleted(self.source_id, str(src.resolve()))
            return
        self.manager._record_moved(self.source_id, str(src.resolve()), str(dest.resolve()))


class FileWatcherManager:
    """Watches enabled sources using native OS events and dispatches debounced batches to ScanManager."""

    def __init__(
        self,
        db: Database,
        scanner: ScanManager,
        *,
        enabled: bool = True,
        debounce_override: float | None = None,
    ) -> None:
        self.db = db
        self.scanner = scanner
        self.sources_repo = SourcesRepository(db)
        self.settings_repo = SettingsRepository(db)
        self._runtime_enabled = enabled
        self._debounce_override = debounce_override

        self._lock = threading.RLock()
        self._observer: Any = None
        self._watches: dict[str, Any] = {}  # source_id -> ObservedWatch
        self._watch_meta: dict[str, dict[str, Any]] = {}  # source_id -> status dict
        self._pending: dict[str, _SourcePendingBatch] = {}
        self._paused = False
        self._closed = False
        self._last_event_at: str | None = None
        self._total_batches_dispatched = 0

        self.include_hidden = False
        self.debounce_seconds = 2.5
        self._global_enabled = True

        self.reload_config()

    def _refresh_settings(self) -> None:
        cfg = self.settings_repo.get_all()
        self._global_enabled = bool(cfg.get("auto_watch_enabled", True))
        self.include_hidden = bool(cfg.get("scan_hidden_files", False))
        raw_debounce = float(cfg.get("watch_debounce_seconds", 2.5))
        if self._debounce_override is not None:
            self.debounce_seconds = max(0.05, float(self._debounce_override))
        else:
            self.debounce_seconds = max(0.2, min(30.0, raw_debounce))

    def _ensure_observer(self) -> Any:
        if self._observer is None or not self._observer.is_alive():
            self._observer = Observer()
            self._observer.daemon = True
            self._observer.start()
        return self._observer

    def _stop_observer(self) -> None:
        obs = self._observer
        self._observer = None
        self._watches.clear()
        if obs is not None:
            try:
                obs.stop()
                obs.join(timeout=3.0)
            except Exception:
                logger.debug("Observer stop ignored error", exc_info=True)

    def reload_config(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._refresh_settings()
            self.sync_sources()

    def sync_sources(self) -> None:
        """Synchronize active OS watches with configured sources in SQLite."""
        with self._lock:
            if self._closed:
                return
            self._refresh_settings()
            self._watch_meta.clear()

            if not self._runtime_enabled or not self._global_enabled or self._paused:
                self._stop_observer()
                return

            sources = self.sources_repo.list_sources()
            desired: dict[str, dict[str, Any]] = {}
            for src in sources:
                if src.get("enabled") and src.get("watch_enabled"):
                    desired[src["id"]] = src

            # Unschedule removed or disabled sources
            if self._observer is not None:
                for sid in list(self._watches.keys()):
                    if sid not in desired:
                        watch = self._watches.pop(sid)
                        try:
                            self._observer.unschedule(watch)
                        except Exception:
                            logger.debug("Unschedule failed for source %s", sid, exc_info=True)
                        self._cancel_pending_timer(sid)

            if not desired:
                self._stop_observer()
                return

            observer = self._ensure_observer()
            for sid, src in desired.items():
                root = Path(src["root_path"])
                if not root.exists():
                    # Unschedule stale watch if path vanished
                    if sid in self._watches:
                        try:
                            observer.unschedule(self._watches.pop(sid))
                        except Exception:
                            pass
                    self._watch_meta[sid] = {
                        "source_id": sid,
                        "name": src["name"],
                        "root_path": src["root_path"],
                        "active": False,
                        "error": "Path currently offline or unreachable",
                    }
                    continue

                if sid in self._watches:
                    self._watch_meta[sid] = {
                        "source_id": sid,
                        "name": src["name"],
                        "root_path": src["root_path"],
                        "active": True,
                        "error": None,
                    }
                    continue

                try:
                    if root.is_file():
                        handler = _SourceEventHandler(self, sid, root.parent, single_file_target=root)
                        watch = observer.schedule(handler, str(root.parent), recursive=False)
                    else:
                        handler = _SourceEventHandler(self, sid, root, single_file_target=None)
                        watch = observer.schedule(handler, str(root), recursive=True)
                    self._watches[sid] = watch
                    self._watch_meta[sid] = {
                        "source_id": sid,
                        "name": src["name"],
                        "root_path": src["root_path"],
                        "active": True,
                        "error": None,
                    }
                except Exception as exc:
                    logger.warning("Could not watch source %s (%s): %s", src["name"], root, exc)
                    self._watch_meta[sid] = {
                        "source_id": sid,
                        "name": src["name"],
                        "root_path": src["root_path"],
                        "active": False,
                        "error": str(exc),
                    }

    def enqueue_startup_catchup(self) -> list[dict[str, Any]]:
        """Queue incremental catch-up scans for enabled watched sources on app startup."""
        with self._lock:
            if self._closed or not self._runtime_enabled:
                return []
            cfg = self.settings_repo.get_all()
            if not cfg.get("auto_watch_enabled", True) or not cfg.get("auto_scan_on_startup", True):
                return []
            jobs: list[dict[str, Any]] = []
            for src in self.sources_repo.list_sources():
                if src.get("enabled") and src.get("watch_enabled") and Path(src["root_path"]).exists():
                    try:
                        jobs.append(self.scanner.enqueue_scan(src["id"]))
                    except Exception:
                        logger.warning("Startup catch-up enqueue failed for %s", src["id"], exc_info=True)
            return jobs

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            for sid in list(self._pending.keys()):
                self._cancel_pending_timer(sid)
            self._pending.clear()
            self._stop_observer()

    def resume(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._paused = False
            self.sync_sources()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for sid in list(self._pending.keys()):
                self._cancel_pending_timer(sid)
            self._pending.clear()
            self._stop_observer()

    def _cancel_pending_timer(self, source_id: str) -> None:
        batch = self._pending.get(source_id)
        if batch and batch.timer is not None:
            batch.timer.cancel()
            batch.timer = None

    def _schedule_flush_locked(self, source_id: str) -> None:
        batch = self._pending.setdefault(source_id, _SourcePendingBatch())
        if batch.timer is not None:
            batch.timer.cancel()
        t = threading.Timer(self.debounce_seconds, self._flush_source, args=(source_id,))
        t.daemon = True
        batch.timer = t
        t.start()

    def _record_changed(self, source_id: str, path_str: str) -> None:
        with self._lock:
            if self._closed or self._paused:
                return
            batch = self._pending.setdefault(source_id, _SourcePendingBatch())
            batch.deleted.discard(path_str)
            batch.changed.add(path_str)
            self._last_event_at = utc_now_iso()
            self._schedule_flush_locked(source_id)

    def _record_deleted(self, source_id: str, path_str: str) -> None:
        with self._lock:
            if self._closed or self._paused:
                return
            batch = self._pending.setdefault(source_id, _SourcePendingBatch())
            batch.changed.discard(path_str)
            batch.deleted.add(path_str)
            self._last_event_at = utc_now_iso()
            self._schedule_flush_locked(source_id)

    def _record_moved(self, source_id: str, src_str: str, dest_str: str) -> None:
        with self._lock:
            if self._closed or self._paused:
                return
            batch = self._pending.setdefault(source_id, _SourcePendingBatch())
            batch.changed.discard(src_str)
            batch.deleted.discard(dest_str)
            # Chain consecutive moves (A -> B then B -> C becomes A -> C)
            chained = False
            for idx, (prev_src, prev_dest) in enumerate(batch.moved):
                if prev_dest == src_str:
                    batch.moved[idx] = (prev_src, dest_str)
                    chained = True
                    break
            if not chained:
                batch.moved.append((src_str, dest_str))
            self._last_event_at = utc_now_iso()
            self._schedule_flush_locked(source_id)

    def _flush_source(self, source_id: str) -> None:
        with self._lock:
            if self._closed or self._paused:
                return
            batch = self._pending.pop(source_id, None)
            if not batch:
                return
            if batch.timer is not None:
                batch.timer.cancel()
                batch.timer = None
            changed = sorted(batch.changed)
            deleted = sorted(batch.deleted)
            moved = list(batch.moved)
            if not changed and not deleted and not moved:
                return
            self._total_batches_dispatched += 1

        self.scanner.enqueue_watch_sync(
            source_id,
            changed_paths=changed,
            deleted_paths=deleted,
            moved_pairs=moved,
        )

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            active_list = list(self._watch_meta.values())
            active_count = sum(1 for w in active_list if w.get("active"))
            return {
                "enabled": self._runtime_enabled and self._global_enabled,
                "running": bool(self._observer is not None and self._observer.is_alive() and not self._paused),
                "paused": self._paused,
                "debounce_seconds": self.debounce_seconds,
                "watched_count": active_count,
                "watched_sources": active_list,
                "pending_batches": len(self._pending),
                "last_event_at": self._last_event_at,
                "total_batches_dispatched": self._total_batches_dispatched,
            }
