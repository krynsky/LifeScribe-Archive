"""Reference-in-place scanner with 4-tier move relinking, incremental watcher sync, safe auto-delete, and cancellable jobs."""

from __future__ import annotations

import hashlib
import logging
import os
import queue
import threading
from pathlib import Path
from typing import Any

from lifescribe.classify.rules import classify_at_import
from lifescribe.config import StorageConfig, utc_now_iso
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.db.repositories.jobs import JobsRepository
from lifescribe.db.repositories.rules import RulesRepository
from lifescribe.db.repositories.settings import SettingsRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.extractors.media_metadata import (
    PHOTO_EXTENSIONS,
    VIDEO_EXTENSIONS,
    compute_photo_media_fingerprint,
    find_photo_sidecars,
    find_video_sidecars,
    generate_thumbnail,
)
from lifescribe.extractors.registry import ExtractorRegistry

logger = logging.getLogger(__name__)

LARGE_FILE_THRESHOLD = 64 * 1024 * 1024  # 64 MB
SAMPLE_SLICE_BYTES = 1 * 1024 * 1024  # 1 MB
SIDECAR_EXTENSIONS = {".xmp", ".srt", ".vtt", ".txt"}


def compute_sidecar_hash(path: Path) -> str:
    """Compute a deterministic hash over any adjacent sidecars (.xmp, .srt, .vtt, .transcript.txt, .txt)."""
    ext = path.suffix.lower()
    if ext in PHOTO_EXTENSIONS:
        sidecars = find_photo_sidecars(path)
    elif ext in VIDEO_EXTENSIONS:
        sidecars = find_video_sidecars(path)
    else:
        return ""
    if not sidecars:
        return ""
    h = hashlib.sha256()
    for sc in sorted(sidecars, key=lambda p: p.name.lower()):
        h.update(sc.name.lower().encode("utf-8"))
        try:
            with sc.open("rb") as f:
                while chunk := f.read(256 * 1024):
                    h.update(chunk)
        except OSError:
            continue
    return h.hexdigest()


def compute_content_hash(path: Path, sidecar_hash: str = "") -> str:
    """Full SHA-256 for files <= 64 MB; fast composite hash for files > 64 MB."""
    size = path.stat().st_size
    h = hashlib.sha256()
    if size <= LARGE_FILE_THRESHOLD:
        with path.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
        return h.hexdigest()

    # Composite fingerprint: size + first 1MB + middle 1MB + last 1MB + sidecar hash
    h.update(f"composite-v1:{size}:".encode())
    with path.open("rb") as f:
        h.update(f.read(SAMPLE_SLICE_BYTES))
        mid = max(0, (size // 2) - (SAMPLE_SLICE_BYTES // 2))
        f.seek(mid)
        h.update(f.read(SAMPLE_SLICE_BYTES))
        tail = max(0, size - SAMPLE_SLICE_BYTES)
        f.seek(tail)
        h.update(f.read(SAMPLE_SLICE_BYTES))
    if sidecar_hash:
        h.update(sidecar_hash.encode("ascii"))
    return "c:" + h.hexdigest()


def resolve_sidecar_parents(sidecar_path: Path) -> list[Path]:
    """If path is a photo/video sidecar (.xmp, .srt, .vtt, .transcript.txt, .txt), find matching adjacent media files."""
    ext = sidecar_path.suffix.lower()
    if ext not in SIDECAR_EXTENSIONS:
        return []
    parent = sidecar_path.parent
    if not parent.is_dir():
        return []

    parents: list[Path] = []
    name = sidecar_path.name
    lower_name = name.lower()

    # Case 1: Double-extension sidecar like photo.jpg.xmp or clip.mp4.srt
    if ext in {".xmp", ".srt", ".vtt"}:
        base_candidate = parent / name[: -len(ext)]
        base_ext = base_candidate.suffix.lower()
        if ext == ".xmp" and base_ext in (PHOTO_EXTENSIONS | VIDEO_EXTENSIONS) and base_candidate.is_file():
            parents.append(base_candidate.resolve())
        elif ext in {".srt", ".vtt"} and base_ext in VIDEO_EXTENSIONS and base_candidate.is_file():
            parents.append(base_candidate.resolve())

    # Case 2: Stem-matching sidecar like photo.xmp, clip.srt, clip.transcript.txt, clip.txt
    if lower_name.endswith(".transcript.txt"):
        stem = name[: -len(".transcript.txt")]
        allowed_exts = VIDEO_EXTENSIONS
    else:
        stem = sidecar_path.stem
        allowed_exts = (PHOTO_EXTENSIONS | VIDEO_EXTENSIONS) if ext == ".xmp" else VIDEO_EXTENSIONS

    try:
        for sibling in parent.iterdir():
            if not sibling.is_file():
                continue
            if sibling.suffix.lower() in allowed_exts and sibling.stem.lower() == stem.lower():
                rp = sibling.resolve()
                if rp not in parents:
                    parents.append(rp)
    except OSError:
        pass
    return parents


def _stat_identity(st: os.stat_result) -> tuple[int | None, int | None]:
    fdev = int(st.st_dev) if getattr(st, "st_dev", 0) else None
    fino = int(st.st_ino) if getattr(st, "st_ino", 0) else None
    return fdev, fino


def _is_hidden_relative(fpath: Path, root: Path) -> bool:
    try:
        rel = fpath.relative_to(root)
        return any(part.startswith(".") for part in rel.parts)
    except ValueError:
        return fpath.name.startswith(".")


def _discover_indexable_files(root: Path, include_hidden: bool = False) -> list[Path]:
    """Walk root folder and skip sidecars that belong to an adjacent photo/video in the same folder."""
    discovered: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        if not include_hidden:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            filenames = [f for f in filenames if not f.startswith(".")]

        folder = Path(dirpath)
        all_paths = [folder / f for f in filenames]
        attached_sidecars: set[Path] = set()

        for p in all_paths:
            ext = p.suffix.lower()
            if ext in PHOTO_EXTENSIONS:
                for sc in find_photo_sidecars(p):
                    attached_sidecars.add(sc.resolve())
            elif ext in VIDEO_EXTENSIONS:
                for sc in find_video_sidecars(p):
                    attached_sidecars.add(sc.resolve())

        for p in all_paths:
            rp = p.resolve()
            if rp in attached_sidecars:
                continue
            discovered.append(rp)

    discovered.sort(key=lambda p: str(p).lower())
    return discovered


class _RelinkIndex:
    """In-memory multi-tier lookup index for matching moved/renamed (and possibly metadata-edited) files."""

    def __init__(self, source_id: str, candidates: list[dict[str, Any]]) -> None:
        self.source_id = source_id
        self.claimed_ids: set[str] = set()
        self._by_ino: dict[tuple[int, int], list[dict[str, Any]]] = {}
        self._by_hash: dict[str, list[dict[str, Any]]] = {}
        self._by_media_fp: dict[str, list[dict[str, Any]]] = {}
        self._seen_ids: set[str] = set()

        # Sort so same-source candidates are always preferred before cross-source candidates
        ordered = sorted(candidates, key=lambda r: (0 if r.get("source_id") == source_id else 1))
        for row in ordered:
            self.add(row)

    def add(self, row: dict[str, Any]) -> None:
        iid = row["id"]
        if iid in self._seen_ids:
            return
        self._seen_ids.add(iid)
        fdev = row.get("file_dev")
        fino = row.get("file_ino")
        if fdev and fino:
            self._by_ino.setdefault((int(fdev), int(fino)), []).append(row)
        ch = row.get("content_hash")
        if ch:
            self._by_hash.setdefault(str(ch), []).append(row)
        mfp = row.get("media_fingerprint")
        if mfp:
            self._by_media_fp.setdefault(str(mfp), []).append(row)

    @property
    def has_media_fingerprints(self) -> bool:
        return bool(self._by_media_fp)

    def _pick(self, rows: list[dict[str, Any]] | None) -> dict[str, Any] | None:
        if not rows:
            return None
        for r in rows:
            if r["id"] not in self.claimed_ids:
                return r
        return None

    def match(
        self,
        *,
        file_dev: int | None,
        file_ino: int | None,
        content_hash: str,
        media_fingerprint: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """Match in priority order: (dev, ino) -> content_hash -> photo media_fingerprint."""
        if file_dev and file_ino:
            hit = self._pick(self._by_ino.get((int(file_dev), int(file_ino))))
            if hit:
                return hit, "inode"
        if content_hash:
            hit = self._pick(self._by_hash.get(content_hash))
            if hit:
                return hit, "content_hash"
        if media_fingerprint:
            hit = self._pick(self._by_media_fp.get(media_fingerprint))
            if hit:
                return hit, "media_fingerprint"
        return None, ""

    def claim(self, item_id: str) -> None:
        self.claimed_ids.add(item_id)


class ScanManager:
    """Reference-in-place scanner with 4-tier move relinking, incremental watcher sync, safe auto-delete, and job queue."""

    def __init__(
        self,
        storage: StorageConfig,
        db: Database,
        registry: ExtractorRegistry | None = None,
    ) -> None:
        self.storage = storage
        self.db = db
        self.registry = registry or ExtractorRegistry()
        self.sources_repo = SourcesRepository(db)
        self.items_repo = ItemsRepository(db)
        self.rules_repo = RulesRepository(db)
        self.jobs_repo = JobsRepository(db)
        self.settings_repo = SettingsRepository(db)

        self._queue: queue.Queue[tuple[Any, ...] | None] = queue.Queue()
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = running, clear = paused
        self._idle_event = threading.Event()
        self._idle_event.set()
        self._stopped = False

        # Mark any orphaned running/queued jobs from a previous crash as interrupted
        self.jobs_repo.mark_interrupted_on_startup()

        self._worker = threading.Thread(target=self._worker_loop, name="lifescribe-scanner", daemon=True)
        self._worker.start()

    def pause(self, timeout: float = 15.0) -> None:
        """Pause background scan worker and wait until any active step yields/finishes."""
        self._pause_event.clear()
        self._idle_event.wait(timeout=timeout)

    def resume(self) -> None:
        self._pause_event.set()

    def close(self) -> None:
        self._stopped = True
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()
        self._pause_event.set()
        self._queue.put(None)
        if self._worker.is_alive():
            self._worker.join(timeout=5.0)

    def enqueue_scan(self, source_id: str) -> dict[str, Any]:
        source = self.sources_repo.get(source_id)
        if not source:
            raise ValueError(f"Source not found: {source_id}")
        job = self.jobs_repo.create(
            "scan",
            payload={
                "source_id": source_id,
                "source_name": source["name"],
                "root_path": source["root_path"],
                "discovered": 0,
                "processed": 0,
                "added": 0,
                "updated": 0,
                "moved": 0,
                "skipped": 0,
                "missing": 0,
                "deleted": 0,
                "offline": 0,
                "failed": 0,
                "mass_delete_guard_triggered": False,
            },
            status="queued",
        )
        with self._lock:
            self._cancel_events[job["id"]] = threading.Event()
        self._queue.put(("scan", job["id"], source_id))
        return job

    def enqueue_watch_sync(
        self,
        source_id: str,
        *,
        changed_paths: list[str],
        deleted_paths: list[str],
        moved_pairs: list[tuple[str, str]],
    ) -> None:
        """Queue an incremental watcher reconciliation batch onto the serialized scanner thread."""
        if self._stopped:
            return
        self._queue.put(("watch_sync", source_id, list(changed_paths), list(deleted_paths), list(moved_pairs)))

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        job = self.jobs_repo.get(job_id)
        if not job:
            return None
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if ev:
                ev.set()
        if job["status"] == "queued":
            return self.jobs_repo.update(job_id, status="cancelled")
        return job

    def _worker_loop(self) -> None:
        while not self._stopped:
            self._pause_event.wait()
            try:
                task = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if task is None:
                break
            self._idle_event.clear()
            kind = task[0]
            try:
                if kind == "scan":
                    _, job_id, source_id = task
                    try:
                        self.scan_source_sync(source_id, job_id=job_id)
                    except Exception as exc:
                        logger.exception("Scan job %s failed", job_id)
                        self.jobs_repo.update(job_id, status="failed", payload_patch={"error": str(exc)})
                    finally:
                        with self._lock:
                            self._cancel_events.pop(job_id, None)
                elif kind == "watch_sync":
                    _, source_id, changed_paths, deleted_paths, moved_pairs = task
                    try:
                        self.reconcile_paths_sync(
                            source_id,
                            changed_paths=changed_paths,
                            deleted_paths=deleted_paths,
                            moved_pairs=moved_pairs,
                        )
                    except Exception:
                        logger.exception("Watcher incremental sync failed for source %s", source_id)
            finally:
                self._idle_event.set()
                self._queue.task_done()

    def _apply_missing_policy(
        self,
        *,
        source: dict[str, Any],
        missing_ids: list[str],
        total_source_items: int,
        guard_threshold: int,
        stats: dict[str, Any],
    ) -> None:
        """Apply source delete_policy with mass-deletion circuit breaker protection."""
        if not missing_ids:
            return
        policy = str(source.get("delete_policy") or "auto_delete")
        if policy == "auto_delete":
            ratio = len(missing_ids) / max(1, total_source_items)
            if (
                guard_threshold > 0
                and total_source_items >= 10
                and len(missing_ids) >= guard_threshold
                and ratio > 0.25
            ):
                # Safety circuit breaker: mark missing and alert user rather than silently purging a large fraction
                self.items_repo.mark_availability(missing_ids, "missing")
                stats["missing"] += len(missing_ids)
                stats["mass_delete_guard_triggered"] = True
                logger.warning(
                    "Mass-deletion guard triggered for source %s (%d/%d items missing); marked missing for review.",
                    source["name"],
                    len(missing_ids),
                    total_source_items,
                )
            else:
                res = self.items_repo.delete_items(missing_ids, thumbnails_dir=self.storage.thumbnails_dir)
                stats["deleted"] += int(res["deleted"])
        else:
            self.items_repo.mark_availability(missing_ids, "missing")
            stats["missing"] += len(missing_ids)

    def scan_source_sync(self, source_id: str, job_id: str | None = None) -> dict[str, Any]:
        """Run a full reference-in-place scan + reconciliation synchronously (also used by worker thread)."""
        source = self.sources_repo.get(source_id)
        if not source:
            raise ValueError(f"Source not found: {source_id}")

        if job_id is None:
            job = self.jobs_repo.create(
                "scan",
                payload={"source_id": source_id, "source_name": source["name"], "root_path": source["root_path"]},
                status="running",
            )
            job_id = job["id"]
        else:
            job = self.jobs_repo.get(job_id)
            if job and job["status"] == "cancelled":
                return job
            self.jobs_repo.update(job_id, status="running")

        with self._lock:
            cancel_event = self._cancel_events.setdefault(job_id, threading.Event())

        stats: dict[str, Any] = {
            "source_id": source_id,
            "source_name": source["name"],
            "root_path": source["root_path"],
            "discovered": 0,
            "processed": 0,
            "added": 0,
            "updated": 0,
            "moved": 0,
            "skipped": 0,
            "missing": 0,
            "deleted": 0,
            "offline": 0,
            "failed": 0,
            "sub_items": 0,
            "offline_root": False,
            "mass_delete_guard_triggered": False,
        }

        settings = self.settings_repo.get_all()
        guard_threshold = int(settings.get("mass_delete_guard_threshold", 50))

        root = Path(source["root_path"])
        if not root.exists():
            # If this was a single-file source whose parent folder still exists, apply missing/delete policy;
            # if the parent/volume is unreachable, ALWAYS mark 'offline' and NEVER auto-delete!
            existing_rows_check = self.items_repo.list_top_level_for_source(source_id)
            if (
                root.parent.exists()
                and len(existing_rows_check) == 1
                and existing_rows_check[0]["canonical_path"] == str(root)
            ):
                self._apply_missing_policy(
                    source=source,
                    missing_ids=[existing_rows_check[0]["id"]],
                    total_source_items=1,
                    guard_threshold=guard_threshold,
                    stats=stats,
                )
            else:
                offline_count = self.items_repo.mark_source_offline(source_id)
                stats["offline"] = offline_count
                stats["offline_root"] = True
            self.jobs_repo.update(job_id, status="completed", payload_patch=stats)
            return self.jobs_repo.get(job_id) or stats

        include_hidden = bool(settings.get("scan_hidden_files", False))
        use_exiftool = bool(settings.get("use_exiftool", True))
        gen_thumbs = bool(settings.get("generate_thumbnails", True))
        default_privacy = str(settings.get("default_privacy_label", "private"))
        saved_rules = self.rules_repo.list_rules(enabled_only=True)

        existing_rows = self.items_repo.list_top_level_for_source(source_id)
        existing_by_path: dict[str, dict[str, Any]] = {r["canonical_path"]: r for r in existing_rows}

        if root.is_file():
            discovered_files = [root.resolve()]
        elif root.is_dir():
            discovered_files = _discover_indexable_files(root, include_hidden=include_hidden)
        else:
            discovered_files = []
        discovered_set = {str(p) for p in discovered_files}
        stats["discovered"] = len(discovered_files)
        self.jobs_repo.update(job_id, payload_patch=stats)

        # Missing candidates from this scan + cross-source previously missing/offline items
        missing_candidates_by_path: dict[str, dict[str, Any]] = {
            p: row
            for p, row in existing_by_path.items()
            if p not in discovered_set and row["availability"] != "missing"
        }
        relink_candidates = list(missing_candidates_by_path.values())
        relink_candidates.extend(self.items_repo.list_relink_candidates())
        relink_index = _RelinkIndex(source_id, relink_candidates)

        for idx, fpath in enumerate(discovered_files, 1):
            if cancel_event.is_set() or self._stopped:
                self.jobs_repo.update(job_id, status="cancelled", payload_patch=stats)
                return self.jobs_repo.get(job_id) or stats
            self._pause_event.wait()

            path_str = str(fpath)
            try:
                st = fpath.stat()
                fsize = int(st.st_size)
                fmtime = float(st.st_mtime)
                fdev, fino = _stat_identity(st)
            except OSError:
                stats["failed"] += 1
                stats["processed"] = idx
                continue

            sidecar_hash = compute_sidecar_hash(fpath)
            existing = existing_by_path.get(path_str)

            # 1. Fast skip unchanged file
            if (
                existing is not None
                and existing["file_size"] == fsize
                and existing["file_mtime"] is not None
                and abs(float(existing["file_mtime"]) - fmtime) < 0.01
                and (existing["sidecar_hash"] or "") == sidecar_hash
            ):
                if existing["availability"] != "available":
                    self.items_repo.mark_availability([existing["id"]], "available")
                stats["skipped"] += 1
                stats["processed"] = idx
                if idx % 25 == 0:
                    self.jobs_repo.update(job_id, payload_patch=stats)
                continue

            try:
                content_hash = compute_content_hash(fpath, sidecar_hash)
            except OSError:
                stats["failed"] += 1
                stats["processed"] = idx
                continue

            media_fp = ""
            is_photo = fpath.suffix.lower() in PHOTO_EXTENSIONS
            if is_photo:
                media_fp = compute_photo_media_fingerprint(fpath)

            # 2. Moved or renamed file? (4-tier cascade: inode -> content_hash -> photo pixel fingerprint, same or cross-source)
            if existing is None:
                moved_item, match_reason = relink_index.match(
                    file_dev=fdev,
                    file_ino=fino,
                    content_hash=content_hash,
                    media_fingerprint=media_fp if (is_photo and relink_index.has_media_fingerprints) else "",
                )
                if moved_item is not None:
                    relink_index.claim(moved_item["id"])
                    missing_candidates_by_path.pop(moved_item["canonical_path"], None)
                    self.items_repo.relink_moved_item(
                        item_id=moved_item["id"],
                        source_id=source_id,
                        new_path=path_str,
                        new_title=fpath.stem,
                        file_size=fsize,
                        file_mtime=fmtime,
                        sidecar_hash=sidecar_hash,
                        file_dev=fdev,
                        file_ino=fino,
                    )
                    # If bytes or sidecar changed alongside the move (e.g., XMP added + moved!), re-extract in place preserving manual!
                    needs_refresh = (
                        match_reason != "content_hash"
                        or (moved_item.get("content_hash") or "") != content_hash
                        or (moved_item.get("sidecar_hash") or "") != sidecar_hash
                    )
                    if needs_refresh:
                        self._extract_and_persist(
                            fpath=fpath,
                            root=root,
                            source=source,
                            existing_item_id=moved_item["id"],
                            content_hash=content_hash,
                            sidecar_hash=sidecar_hash,
                            file_size=fsize,
                            file_mtime=fmtime,
                            file_dev=fdev,
                            file_ino=fino,
                            media_fingerprint=media_fp,
                            saved_rules=saved_rules,
                            default_privacy=default_privacy,
                            use_exiftool=use_exiftool,
                            gen_thumbs=gen_thumbs,
                            stats=stats,
                        )
                    stats["moved"] += 1
                    stats["processed"] = idx
                    if idx % 25 == 0:
                        self.jobs_repo.update(job_id, payload_patch=stats)
                    continue

            # 3. Updated in place OR newly discovered file
            is_update = existing is not None
            self._extract_and_persist(
                fpath=fpath,
                root=root,
                source=source,
                existing_item_id=existing["id"] if existing else None,
                content_hash=content_hash,
                sidecar_hash=sidecar_hash,
                file_size=fsize,
                file_mtime=fmtime,
                file_dev=fdev,
                file_ino=fino,
                media_fingerprint=media_fp,
                saved_rules=saved_rules,
                default_privacy=default_privacy,
                use_exiftool=use_exiftool,
                gen_thumbs=gen_thumbs,
                stats=stats,
            )
            if is_update:
                stats["updated"] += 1
            else:
                stats["added"] += 1
            stats["processed"] = idx
            if idx % 10 == 0:
                self.jobs_repo.update(job_id, payload_patch=stats)

        # 4. Handle remaining missing files according to source delete_policy (+ circuit breaker)
        remaining_missing_ids = [
            row["id"]
            for row in missing_candidates_by_path.values()
            if row["id"] not in relink_index.claimed_ids
        ]
        self._apply_missing_policy(
            source=source,
            missing_ids=remaining_missing_ids,
            total_source_items=len(existing_rows),
            guard_threshold=guard_threshold,
            stats=stats,
        )

        self.sources_repo.mark_scanned(source_id, utc_now_iso())
        self.jobs_repo.update(job_id, status="completed", payload_patch=stats)
        return self.jobs_repo.get(job_id) or stats

    def reconcile_paths_sync(
        self,
        source_id: str,
        *,
        changed_paths: list[str],
        deleted_paths: list[str],
        moved_pairs: list[tuple[str, str]],
    ) -> dict[str, Any]:
        """Incrementally reconcile a debounced batch of OS filesystem events for one source."""
        source = self.sources_repo.get(source_id)
        if not source or not source.get("enabled", True):
            return {"skipped_source": True}

        root = Path(source["root_path"])
        if not root.exists():
            # Volume/folder went offline — NEVER auto-delete!
            offline_count = self.items_repo.mark_source_offline(source_id)
            if offline_count > 0:
                self.jobs_repo.create(
                    "watch_sync",
                    payload={
                        "source_id": source_id,
                        "source_name": source["name"],
                        "root_path": source["root_path"],
                        "added": 0,
                        "updated": 0,
                        "moved": 0,
                        "skipped": 0,
                        "missing": 0,
                        "deleted": 0,
                        "offline": offline_count,
                        "failed": 0,
                        "offline_root": True,
                        "mass_delete_guard_triggered": False,
                    },
                    status="completed",
                )
            return {"offline": offline_count, "offline_root": True}

        settings = self.settings_repo.get_all()
        include_hidden = bool(settings.get("scan_hidden_files", False))
        use_exiftool = bool(settings.get("use_exiftool", True))
        gen_thumbs = bool(settings.get("generate_thumbnails", True))
        default_privacy = str(settings.get("default_privacy_label", "private"))
        guard_threshold = int(settings.get("mass_delete_guard_threshold", 50))
        saved_rules = self.rules_repo.list_rules(enabled_only=True)

        stats: dict[str, Any] = {
            "source_id": source_id,
            "source_name": source["name"],
            "root_path": source["root_path"],
            "added": 0,
            "updated": 0,
            "moved": 0,
            "skipped": 0,
            "missing": 0,
            "deleted": 0,
            "offline": 0,
            "failed": 0,
            "sub_items": 0,
            "offline_root": False,
            "mass_delete_guard_triggered": False,
        }

        existing_rows = self.items_repo.list_top_level_for_source(source_id)
        existing_by_path: dict[str, dict[str, Any]] = {r["canonical_path"]: r for r in existing_rows}

        # Step A: Process direct OS move/rename events first (files AND whole folders!)
        handled_changed: set[str] = set()
        handled_deleted: set[str] = set()

        for old_raw, new_raw in moved_pairs:
            old_p = Path(old_raw).resolve()
            new_p = Path(new_raw).resolve()
            old_str, new_str = str(old_p), str(new_p)

            # Check if a whole directory was moved/renamed
            if new_p.is_dir():
                count = self.items_repo.relink_moved_directory(
                    source_id=source_id,
                    old_dir=old_str,
                    new_dir=new_str,
                )
                if count > 0:
                    stats["moved"] += count
                    existing_rows = self.items_repo.list_top_level_for_source(source_id)
                    existing_by_path = {r["canonical_path"]: r for r in existing_rows}
                continue

            # If a sidecar was moved/renamed, mark both old and new sidecar parents as changed
            old_sc_parents = resolve_sidecar_parents(old_p)
            new_sc_parents = resolve_sidecar_parents(new_p)
            if old_sc_parents or new_sc_parents:
                for p in old_sc_parents + new_sc_parents:
                    changed_paths.append(str(p))
                handled_deleted.add(old_str)
                handled_changed.add(new_str)
                continue

            # Regular file move within watched source
            moved_row = existing_by_path.get(old_str)
            if moved_row is not None and new_p.is_file():
                try:
                    st = new_p.stat()
                    fsize = int(st.st_size)
                    fmtime = float(st.st_mtime)
                    fdev, fino = _stat_identity(st)
                    sidecar_hash = compute_sidecar_hash(new_p)
                    self.items_repo.relink_moved_item(
                        item_id=moved_row["id"],
                        source_id=source_id,
                        new_path=new_str,
                        new_title=new_p.stem,
                        file_size=fsize,
                        file_mtime=fmtime,
                        sidecar_hash=sidecar_hash,
                        file_dev=fdev,
                        file_ino=fino,
                    )
                    existing_by_path.pop(old_str, None)
                    moved_row["canonical_path"] = new_str
                    existing_by_path[new_str] = moved_row
                    handled_deleted.add(old_str)

                    # If file content or sidecar also changed during the move, refresh metadata in place
                    if (
                        moved_row["file_size"] != fsize
                        or moved_row["file_mtime"] is None
                        or abs(float(moved_row["file_mtime"]) - fmtime) >= 0.01
                        or (moved_row.get("sidecar_hash") or "") != sidecar_hash
                    ):
                        content_hash = compute_content_hash(new_p, sidecar_hash)
                        media_fp = compute_photo_media_fingerprint(new_p) if new_p.suffix.lower() in PHOTO_EXTENSIONS else ""
                        self._extract_and_persist(
                            fpath=new_p,
                            root=root,
                            source=source,
                            existing_item_id=moved_row["id"],
                            content_hash=content_hash,
                            sidecar_hash=sidecar_hash,
                            file_size=fsize,
                            file_mtime=fmtime,
                            file_dev=fdev,
                            file_ino=fino,
                            media_fingerprint=media_fp,
                            saved_rules=saved_rules,
                            default_privacy=default_privacy,
                            use_exiftool=use_exiftool,
                            gen_thumbs=gen_thumbs,
                            stats=stats,
                        )
                    handled_changed.add(new_str)
                    stats["moved"] += 1
                except OSError:
                    stats["failed"] += 1

        # Step B: Normalize deleted_paths & expand sidecars to their parent media files
        effective_changed: list[Path] = []
        seen_changed: set[str] = set()

        def _add_changed(p: Path) -> None:
            rp = p.resolve()
            ps = str(rp)
            if ps in handled_changed or ps in seen_changed:
                return
            if not include_hidden and _is_hidden_relative(rp, root):
                return
            seen_changed.add(ps)
            effective_changed.append(rp)

        pending_missing_by_path: dict[str, dict[str, Any]] = {}
        for d_raw in deleted_paths:
            dp = Path(d_raw).resolve()
            ds = str(dp)
            if ds in handled_deleted:
                continue
            # If the path exists again (atomic save temp-swap!), treat as changed instead of deleted
            if dp.exists():
                if dp.is_file():
                    _add_changed(dp)
                continue
            # If a sidecar was deleted, refresh its parent photo/video instead of deleting anything
            sc_parents = resolve_sidecar_parents(dp)
            if sc_parents:
                for p in sc_parents:
                    _add_changed(p)
                continue
            # Direct file deletion
            if ds in existing_by_path:
                pending_missing_by_path[ds] = existing_by_path[ds]
            else:
                # Could be a deleted directory — gather any indexed items that lived underneath it
                prefix = ds.rstrip("\\/")
                for path_key, row in existing_by_path.items():
                    if path_key.startswith(prefix + "\\") or path_key.startswith(prefix + "/"):
                        if not Path(path_key).exists():
                            pending_missing_by_path[path_key] = row

        for c_raw in changed_paths:
            cp = Path(c_raw).resolve()
            if not cp.is_file():
                continue
            # Check if this path is an attached sidecar for an adjacent photo/video
            sc_parents = resolve_sidecar_parents(cp)
            if sc_parents:
                for p in sc_parents:
                    _add_changed(p)
                continue
            _add_changed(cp)

        # Build 4-tier relink index from batch-deleted items + cross-source previously missing/offline items
        relink_candidates = list(pending_missing_by_path.values())
        relink_candidates.extend(self.items_repo.list_relink_candidates())
        relink_index = _RelinkIndex(source_id, relink_candidates)

        # Step C: Process added & updated paths (resolving cut-and-paste / cross-folder moves before deleting!)
        for fpath in effective_changed:
            if self._stopped:
                break
            path_str = str(fpath)
            if not fpath.is_file():
                continue
            try:
                st = fpath.stat()
                fsize = int(st.st_size)
                fmtime = float(st.st_mtime)
                fdev, fino = _stat_identity(st)
            except OSError:
                stats["failed"] += 1
                continue

            sidecar_hash = compute_sidecar_hash(fpath)
            existing = existing_by_path.get(path_str)

            # Fast skip unchanged
            if (
                existing is not None
                and existing["file_size"] == fsize
                and existing["file_mtime"] is not None
                and abs(float(existing["file_mtime"]) - fmtime) < 0.01
                and (existing["sidecar_hash"] or "") == sidecar_hash
            ):
                if existing["availability"] != "available":
                    self.items_repo.mark_availability([existing["id"]], "available")
                stats["skipped"] += 1
                continue

            try:
                content_hash = compute_content_hash(fpath, sidecar_hash)
            except OSError:
                stats["failed"] += 1
                continue

            is_photo = fpath.suffix.lower() in PHOTO_EXTENSIONS
            media_fp = compute_photo_media_fingerprint(fpath) if is_photo else ""

            if existing is None:
                moved_item, match_reason = relink_index.match(
                    file_dev=fdev,
                    file_ino=fino,
                    content_hash=content_hash,
                    media_fingerprint=media_fp if (is_photo and relink_index.has_media_fingerprints) else "",
                )
                if moved_item is not None:
                    relink_index.claim(moved_item["id"])
                    pending_missing_by_path.pop(moved_item["canonical_path"], None)
                    self.items_repo.relink_moved_item(
                        item_id=moved_item["id"],
                        source_id=source_id,
                        new_path=path_str,
                        new_title=fpath.stem,
                        file_size=fsize,
                        file_mtime=fmtime,
                        sidecar_hash=sidecar_hash,
                        file_dev=fdev,
                        file_ino=fino,
                    )
                    needs_refresh = (
                        match_reason != "content_hash"
                        or (moved_item.get("content_hash") or "") != content_hash
                        or (moved_item.get("sidecar_hash") or "") != sidecar_hash
                    )
                    if needs_refresh:
                        self._extract_and_persist(
                            fpath=fpath,
                            root=root,
                            source=source,
                            existing_item_id=moved_item["id"],
                            content_hash=content_hash,
                            sidecar_hash=sidecar_hash,
                            file_size=fsize,
                            file_mtime=fmtime,
                            file_dev=fdev,
                            file_ino=fino,
                            media_fingerprint=media_fp,
                            saved_rules=saved_rules,
                            default_privacy=default_privacy,
                            use_exiftool=use_exiftool,
                            gen_thumbs=gen_thumbs,
                            stats=stats,
                        )
                    stats["moved"] += 1
                    continue

            is_update = existing is not None
            self._extract_and_persist(
                fpath=fpath,
                root=root,
                source=source,
                existing_item_id=existing["id"] if existing else None,
                content_hash=content_hash,
                sidecar_hash=sidecar_hash,
                file_size=fsize,
                file_mtime=fmtime,
                file_dev=fdev,
                file_ino=fino,
                media_fingerprint=media_fp,
                saved_rules=saved_rules,
                default_privacy=default_privacy,
                use_exiftool=use_exiftool,
                gen_thumbs=gen_thumbs,
                stats=stats,
            )
            if is_update:
                stats["updated"] += 1
            else:
                stats["added"] += 1

        # Step D: Process any genuinely deleted paths (re-verifying root still exists and files are absent)
        if root.exists():
            remaining_missing_ids = [
                row["id"]
                for p_str, row in pending_missing_by_path.items()
                if row["id"] not in relink_index.claimed_ids and not Path(p_str).exists()
            ]
            self._apply_missing_policy(
                source=source,
                missing_ids=remaining_missing_ids,
                total_source_items=len(existing_rows),
                guard_threshold=guard_threshold,
                stats=stats,
            )

        any_change = (
            stats["added"] + stats["updated"] + stats["moved"] + stats["deleted"] + stats["missing"] + stats["failed"]
        ) > 0
        if any_change:
            self.sources_repo.mark_scanned(source_id, utc_now_iso())
            self.jobs_repo.create("watch_sync", payload=stats, status="completed")
        return stats

    def rescan_item_sync(self, item_id: str) -> dict[str, Any]:
        """Force immediate re-extraction of a single item (even if mtime/size did not change)."""
        item = self.items_repo.get_detail(item_id)
        if not item:
            raise ValueError(f"Item not found: {item_id}")
        if item.get("parent_item_id"):
            raise ValueError("Cannot rescan a virtual child record directly; rescan its parent file.")

        source = self.sources_repo.get(item["source_id"])
        if not source:
            raise ValueError(f"Source not found for item: {item['source_id']}")

        root = Path(source["root_path"])
        fpath = Path(item["canonical_path"])

        if not root.exists():
            self.items_repo.mark_availability([item_id], "offline")
            return {"status": "offline", "item": self.items_repo.get_detail(item_id)}

        if not fpath.is_file():
            policy = str(source.get("delete_policy") or "auto_delete")
            if policy == "auto_delete":
                self.items_repo.delete_items([item_id], thumbnails_dir=self.storage.thumbnails_dir)
                return {"status": "deleted", "item_id": item_id}
            self.items_repo.mark_availability([item_id], "missing")
            return {"status": "missing", "item": self.items_repo.get_detail(item_id)}

        settings = self.settings_repo.get_all()
        use_exiftool = bool(settings.get("use_exiftool", True))
        gen_thumbs = bool(settings.get("generate_thumbnails", True))
        default_privacy = str(settings.get("default_privacy_label", "private"))
        saved_rules = self.rules_repo.list_rules(enabled_only=True)

        st = fpath.stat()
        fsize = int(st.st_size)
        fmtime = float(st.st_mtime)
        fdev, fino = _stat_identity(st)
        sidecar_hash = compute_sidecar_hash(fpath)
        content_hash = compute_content_hash(fpath, sidecar_hash)
        media_fp = compute_photo_media_fingerprint(fpath) if fpath.suffix.lower() in PHOTO_EXTENSIONS else ""
        stats: dict[str, Any] = {"failed": 0, "sub_items": 0}

        self._extract_and_persist(
            fpath=fpath,
            root=root,
            source=source,
            existing_item_id=item_id,
            content_hash=content_hash,
            sidecar_hash=sidecar_hash,
            file_size=fsize,
            file_mtime=fmtime,
            file_dev=fdev,
            file_ino=fino,
            media_fingerprint=media_fp,
            saved_rules=saved_rules,
            default_privacy=default_privacy,
            use_exiftool=use_exiftool,
            gen_thumbs=gen_thumbs,
            stats=stats,
        )
        return {"status": "updated", "item": self.items_repo.get_detail(item_id)}

    def _extract_and_persist(
        self,
        *,
        fpath: Path,
        root: Path,
        source: dict[str, Any],
        existing_item_id: str | None,
        content_hash: str,
        sidecar_hash: str,
        file_size: int,
        file_mtime: float,
        file_dev: int | None = None,
        file_ino: int | None = None,
        media_fingerprint: str = "",
        saved_rules: list[dict[str, Any]],
        default_privacy: str,
        use_exiftool: bool,
        gen_thumbs: bool,
        stats: dict[str, Any],
    ) -> str:
        extraction = self.registry.extract(fpath, use_exiftool=use_exiftool)
        if extraction.extraction_status == "failed":
            stats["failed"] += 1

        outcome = classify_at_import(
            file_path=fpath,
            root_path=root,
            source=source,
            extraction=extraction,
            saved_rules=saved_rules,
            default_privacy_label=default_privacy,
        )

        all_tags = [t.to_dict() for t in extraction.tags] + [t.to_dict() for t in outcome.extra_tags]
        item_id = self.items_repo.upsert_scanned_item(
            existing_item_id=existing_item_id,
            source_id=source["id"],
            parent_item_id=None,
            content_hash=content_hash,
            sidecar_hash=sidecar_hash,
            canonical_path=str(fpath),
            title=extraction.title or fpath.stem,
            extension=fpath.suffix.lower(),
            mime_type=extraction.mime_type,
            file_size=file_size,
            file_mtime=file_mtime,
            file_dev=file_dev,
            file_ino=file_ino,
            media_fingerprint=media_fingerprint,
            extraction_status=extraction.extraction_status,
            extractor_name=extraction.extractor_name,
            warning=extraction.warning,
            domain=outcome.domain,
            domain_source=outcome.domain_source,
            content_type=outcome.content_type,
            source_platform=outcome.source_platform,
            privacy_label=outcome.privacy_label,
            primary_date=extraction.primary_date,
            primary_date_type=extraction.primary_date_type,
            word_count=extraction.word_count,
            duration_seconds=extraction.duration_seconds,
            metadata=extraction.metadata,
            dates=[d.to_dict() for d in extraction.dates],
            locations=[loc.to_dict() for loc in extraction.locations],
            tags=all_tags,
            chunks=[c.to_dict() for c in extraction.chunks],
        )

        # Generate lightweight content-hashed JPEG thumbnail for photos (max 600px)
        if gen_thumbs and fpath.suffix.lower() in PHOTO_EXTENSIONS:
            thumb_dest = self.storage.thumbnails_dir / f"{content_hash.replace(':', '_')}.jpg"
            generate_thumbnail(fpath, thumb_dest, max_dim=600)

        # Persist extracted sub-items in batched transactions (e.g. WordPress WXR posts or Outlook PST/OST emails)
        if extraction.sub_items:
            self.items_repo.delete_auto_children(item_id)
            child_records: list[dict[str, Any]] = []
            for sub in extraction.sub_items:
                sub_hash = hashlib.sha256(f"{content_hash}:{sub.sub_id}".encode()).hexdigest()
                sub_domain = outcome.domain if outcome.domain != "Unclassified" else (sub.suggested_domain or "Unclassified")
                sub_domain_source = outcome.domain_source if outcome.domain != "Unclassified" else "signature"
                child_records.append(
                    {
                        "source_id": source["id"],
                        "parent_item_id": item_id,
                        "content_hash": sub_hash,
                        "canonical_path": f"{fpath}#{sub.sub_id}",
                        "title": sub.title,
                        "extension": fpath.suffix.lower(),
                        "mime_type": extraction.mime_type,
                        "file_mtime": file_mtime,
                        "extraction_status": sub.extraction_status,
                        "extractor_name": extraction.extractor_name,
                        "warning": sub.warning,
                        "domain": sub_domain,
                        "domain_source": sub_domain_source,
                        "content_type": sub.content_type,
                        "source_platform": sub.source_platform,
                        "privacy_label": outcome.privacy_label,
                        "primary_date": sub.primary_date,
                        "primary_date_type": sub.primary_date_type,
                        "word_count": sum(len(c.text.split()) for c in sub.chunks),
                        "metadata": sub.metadata,
                        "dates": [d.to_dict() for d in sub.dates],
                        "locations": [loc.to_dict() for loc in sub.locations],
                        "tags": [t.to_dict() for t in sub.tags],
                        "chunks": [c.to_dict() for c in sub.chunks],
                    }
                )
            stats["sub_items"] += self.items_repo.insert_auto_children_batch(child_records)

        return item_id
