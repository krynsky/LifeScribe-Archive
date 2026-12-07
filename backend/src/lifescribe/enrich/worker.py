"""Optional background media transcription (faster-whisper / OpenAI-compat) and local PDF OCR workers."""

from __future__ import annotations

import logging
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from lifescribe.config import StorageConfig, utc_now_iso
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import rebuild_item_fts
from lifescribe.db.repositories.jobs import JobsRepository
from lifescribe.db.repositories.settings import SettingsRepository
from lifescribe.extractors.media_metadata import PHOTO_EXTENSIONS
from lifescribe.extractors.registry import get_capabilities
from lifescribe.llm.privacy import validate_endpoint

logger = logging.getLogger(__name__)

ENRICHMENT_CONFIG_KEY = "enrichment_config"

DEFAULT_ENRICHMENT_CONFIG: dict[str, Any] = {
    "whisper_provider": "none",  # 'none' | 'faster_whisper' | 'openai_compatible'
    "whisper_model": "base",
    "whisper_device": "auto",  # 'auto' | 'cpu' | 'cuda'
    "whisper_base_url": "http://127.0.0.1:8000/v1",
    "whisper_language": "",
    "allow_lan": True,
    "allow_cloud": False,
    "ocr_enabled": False,
    "ocr_language": "eng",
    "ocr_max_pages": 50,
}


@dataclass(frozen=True)
class TranscriptSegment:
    start_sec: float | None
    end_sec: float | None
    text: str


@dataclass(frozen=True)
class _EnrichTask:
    job_id: str
    kind: str  # 'transcribe' | 'ocr'
    item_ids: list[str] | None
    limit: int
    target: str = "pdfs"  # for ocr: 'pdfs' | 'images' | 'all'


def _fmt_ts(sec: float | None) -> str:
    if sec is None or sec < 0:
        return "00:00:00"
    total = int(round(sec))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _group_segments_into_chunks(segments: list[TranscriptSegment]) -> list[dict[str, Any]]:
    """Group Whisper timestamped segments into readable ~45s / ~900-char chunks with exact start/end times."""
    chunks: list[dict[str, Any]] = []
    buf_texts: list[str] = []
    chunk_start: float | None = None
    chunk_end: float | None = None

    def _flush() -> None:
        nonlocal buf_texts, chunk_start, chunk_end
        joined = " ".join(t.strip() for t in buf_texts if t.strip()).strip()
        if not joined:
            buf_texts = []
            chunk_start = None
            chunk_end = None
            return
        if chunk_start is not None and chunk_end is not None:
            locator = f"{_fmt_ts(chunk_start)}–{_fmt_ts(chunk_end)}"
        elif chunk_start is not None:
            locator = _fmt_ts(chunk_start)
        else:
            locator = f"Transcript Part {len(chunks) + 1}"
        chunks.append(
            {
                "locator": locator,
                "text": joined,
                "start_time_sec": round(chunk_start, 2) if chunk_start is not None else None,
                "end_time_sec": round(chunk_end, 2) if chunk_end is not None else None,
            }
        )
        buf_texts = []
        chunk_start = None
        chunk_end = None

    for seg in segments:
        txt = (seg.text or "").strip()
        if not txt:
            continue
        if chunk_start is None:
            chunk_start = seg.start_sec
        buf_texts.append(txt)
        chunk_end = seg.end_sec if seg.end_sec is not None else chunk_end
        dur = (chunk_end - chunk_start) if (chunk_start is not None and chunk_end is not None) else 0.0
        char_len = sum(len(t) for t in buf_texts)
        if dur >= 45.0 or char_len >= 900:
            _flush()
    _flush()
    return chunks


class EnrichmentManager:
    """Non-blocking background worker for optional audio/video transcription and scanned PDF OCR."""

    def __init__(
        self,
        storage: StorageConfig,
        db: Database,
        *,
        api_key_getter: Callable[[str], str] | None = None,
        transcribe_override: Callable[[Path], list[dict[str, Any]]] | None = None,
        ocr_override: Callable[[Path], list[tuple[int, str]]] | None = None,
    ) -> None:
        self.storage = storage
        self.db = db
        self.jobs = JobsRepository(db)
        self.settings = SettingsRepository(db)
        self._api_key_getter = api_key_getter
        self._transcribe_override = transcribe_override
        self._ocr_override = ocr_override

        self._queue: queue.Queue[_EnrichTask | None] = queue.Queue()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._active_lock = threading.Lock()
        self._active_cancel = threading.Event()
        self._active_job_id: str | None = None
        self._model_lock = threading.Lock()
        self._whisper_model: Any = None
        self._whisper_model_key: tuple[str, str] | None = None

        self._worker = threading.Thread(target=self._run_loop, name="lifescribe-enrichment", daemon=True)
        self._worker.start()

    def get_config(self) -> dict[str, Any]:
        stored = self.settings.get(ENRICHMENT_CONFIG_KEY)
        merged = dict(DEFAULT_ENRICHMENT_CONFIG)
        if isinstance(stored, dict):
            merged.update(stored)
        return merged

    def save_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        cfg = self.get_config()
        for key in DEFAULT_ENRICHMENT_CONFIG:
            if key in patch and patch[key] is not None:
                cfg[key] = patch[key]
        if cfg["whisper_provider"] not in ("none", "faster_whisper", "openai_compatible"):
            raise ValueError(f"Unsupported whisper_provider: {cfg['whisper_provider']}")
        if cfg["whisper_provider"] == "openai_compatible":
            validate_endpoint(
                str(cfg["whisper_base_url"]),
                allow_lan=bool(cfg.get("allow_lan", True)),
                allow_cloud=bool(cfg.get("allow_cloud", False)),
            )
        cfg["ocr_max_pages"] = max(1, min(int(cfg.get("ocr_max_pages") or 50), 500))
        self.settings.set(ENRICHMENT_CONFIG_KEY, cfg)
        return cfg

    def get_status(self) -> dict[str, Any]:
        cfg = self.get_config()
        caps = get_capabilities()
        with self.db.read() as conn:
            untranscribed_media = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM items i
                    WHERE i.content_type IN ('audio', 'video')
                      AND i.availability = 'available'
                      AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.item_id = i.id)
                    """
                ).fetchone()[0]
            )
            transcribed_media = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM items i
                    WHERE i.content_type IN ('audio', 'video')
                      AND EXISTS (SELECT 1 FROM chunks c WHERE c.item_id = i.id)
                    """
                ).fetchone()[0]
            )
            pdfs_needing_ocr = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM items i
                    WHERE lower(i.extension) = '.pdf'
                      AND i.availability = 'available'
                      AND (
                          lower(COALESCE(i.warning, '')) LIKE '%ocr%'
                          OR (i.word_count = 0 AND i.extraction_status IN ('metadata_only', 'partial'))
                      )
                    """
                ).fetchone()[0]
            )
            images_without_ocr = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM items i
                    WHERE i.content_type = 'photo'
                      AND i.availability = 'available'
                      AND NOT EXISTS (
                          SELECT 1 FROM chunks c
                          WHERE c.item_id = i.id AND lower(c.locator) LIKE '%ocr%'
                      )
                    """
                ).fetchone()[0]
            )
        recent_jobs = [
            j for j in self.jobs.list_jobs(limit=25) if j.get("job_type") in ("transcribe", "ocr")
        ][:10]
        return {
            "config": cfg,
            "capabilities": {
                "faster_whisper_available": caps["faster_whisper_available"],
                "ffmpeg_available": caps["ffmpeg_available"],
                "transcription_status": caps["transcription_status"],
                "tesseract_available": caps["tesseract_available"],
                "image_ocr_ready": bool(caps["tesseract_available"]),
                "ocr_ready": caps["ocr_ready"],
                "ocr_status": caps["ocr_status"],
            },
            "counts": {
                "untranscribed_media": untranscribed_media,
                "transcribed_media": transcribed_media,
                "pdfs_needing_ocr": pdfs_needing_ocr,
                "images_without_ocr": images_without_ocr,
            },
            "active_job_id": self._active_job_id,
            "recent_jobs": recent_jobs,
        }

    def enqueue_transcription(self, *, item_ids: list[str] | None = None, limit: int = 25) -> dict[str, Any]:
        cfg = self.get_config()
        if self._transcribe_override is None and cfg["whisper_provider"] == "none":
            raise ValueError(
                "Transcription provider is disabled. Select 'Local faster-whisper' or an OpenAI-compatible Whisper endpoint first."
            )
        job = self.jobs.create(
            "transcribe",
            payload={"message": "Queued media transcription", "progress_done": 0, "progress_total": 0},
        )
        self._queue.put(_EnrichTask(job_id=job["id"], kind="transcribe", item_ids=item_ids, limit=max(1, min(limit, 200))))
        return job

    def enqueue_ocr(
        self,
        *,
        item_ids: list[str] | None = None,
        limit: int = 25,
        target: str = "pdfs",
    ) -> dict[str, Any]:
        if target not in ("pdfs", "images", "all"):
            raise ValueError(f"Unsupported OCR target: {target}")
        caps = get_capabilities()
        if self._ocr_override is None:
            if target == "images" and not caps["tesseract_available"]:
                raise ValueError("Image OCR requires Tesseract installed on PATH.")
            if target in ("pdfs", "all") and not caps["ocr_ready"]:
                if not (item_ids and caps["tesseract_available"]):
                    raise ValueError(
                        "PDF OCR requires Tesseract on PATH plus optional packages (`uv sync --extra ocr`)."
                    )
        label = {"pdfs": "scanned PDF OCR", "images": "image OCR", "all": "PDF & image OCR"}[target]
        job = self.jobs.create(
            "ocr",
            payload={"message": f"Queued {label}", "target": target, "progress_done": 0, "progress_total": 0},
        )
        self._queue.put(
            _EnrichTask(
                job_id=job["id"],
                kind="ocr",
                item_ids=item_ids,
                limit=max(1, min(limit, 200)),
                target=target,
            )
        )
        return job

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        with self._active_lock:
            if self._active_job_id == job_id:
                self._active_cancel.set()
        job = self.jobs.get(job_id)
        if not job:
            return None
        if job["status"] in ("queued", "running"):
            self.jobs.update(job_id, status="cancelled", payload_patch={"message": "Cancelled by user"})
        return self.jobs.get(job_id)

    def pause(self) -> None:
        self._pause_event.set()
        for _ in range(100):
            if self._active_job_id is None:
                return
            time.sleep(0.05)

    def resume(self) -> None:
        self._pause_event.clear()

    def close(self) -> None:
        self._stop_event.set()
        self._active_cancel.set()
        self._queue.put(None)
        if self._worker.is_alive():
            self._worker.join(timeout=2.0)
        with self._model_lock:
            self._whisper_model = None
            self._whisper_model_key = None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                time.sleep(0.1)
                continue
            try:
                task = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if task is None:
                break
            while self._pause_event.is_set() and not self._stop_event.is_set():
                time.sleep(0.1)
            if self._stop_event.is_set():
                break

            with self._active_lock:
                self._active_job_id = task.job_id
                self._active_cancel.clear()
            try:
                if task.kind == "transcribe":
                    self._execute_transcription(task)
                elif task.kind == "ocr":
                    self._execute_ocr(task)
            except Exception as exc:
                logger.exception("Enrichment job %s (%s) failed: %s", task.job_id, task.kind, exc)
                self.jobs.update(
                    task.job_id,
                    status="failed",
                    payload_patch={"message": f"{task.kind} failed: {exc}", "error": str(exc)},
                )
            finally:
                with self._active_lock:
                    self._active_job_id = None
                    self._active_cancel.clear()

    def _load_whisper_model(self, model_name: str, device: str) -> Any:
        key = (model_name, device)
        with self._model_lock:
            if self._whisper_model is not None and self._whisper_model_key == key:
                return self._whisper_model
            try:
                from faster_whisper import WhisperModel  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError(
                    "faster-whisper is not installed. Run `uv sync --extra transcription` or configure an OpenAI-compatible Whisper endpoint."
                ) from exc
            compute_type = "int8" if device == "cpu" else "default"
            self._whisper_model = WhisperModel(model_name, device=device, compute_type=compute_type)
            self._whisper_model_key = key
            return self._whisper_model

    def _transcribe_file(self, path: Path, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        if self._transcribe_override is not None:
            raw_segs = self._transcribe_override(path)
            segs = [
                TranscriptSegment(
                    start_sec=s.get("start_sec"),
                    end_sec=s.get("end_sec"),
                    text=str(s.get("text") or ""),
                )
                for s in raw_segs
            ]
            return _group_segments_into_chunks(segs)

        provider = cfg["whisper_provider"]
        if provider == "faster_whisper":
            model = self._load_whisper_model(str(cfg["whisper_model"]), str(cfg.get("whisper_device") or "auto"))
            lang = str(cfg.get("whisper_language") or "").strip() or None
            seg_iter, _info = model.transcribe(str(path), language=lang, vad_filter=True)
            segs = [
                TranscriptSegment(start_sec=float(s.start), end_sec=float(s.end), text=str(s.text or ""))
                for s in seg_iter
            ]
            return _group_segments_into_chunks(segs)

        if provider == "openai_compatible":
            base = validate_endpoint(
                str(cfg["whisper_base_url"]),
                allow_lan=bool(cfg.get("allow_lan", True)),
                allow_cloud=bool(cfg.get("allow_cloud", False)),
            )
            headers: dict[str, str] = {}
            if self._api_key_getter:
                key = self._api_key_getter("whisper") or self._api_key_getter("openai")
                if key:
                    headers["Authorization"] = f"Bearer {key}"
            data: dict[str, str] = {
                "model": str(cfg.get("whisper_model") or "whisper-1"),
                "response_format": "verbose_json",
            }
            if cfg.get("whisper_language"):
                data["language"] = str(cfg["whisper_language"]).strip()

            with (
                path.open("rb") as fh,
                httpx.Client(timeout=300.0, follow_redirects=False, trust_env=False) as client,
            ):
                resp = client.post(
                    f"{base}/audio/transcriptions",
                    headers=headers,
                    data=data,
                    files={"file": (path.name, fh, "application/octet-stream")},
                )
                if resp.status_code >= 400:
                    raise RuntimeError(f"Whisper endpoint HTTP {resp.status_code}: {resp.text[:240]}")
                payload = resp.json()
            if isinstance(payload.get("segments"), list) and payload["segments"]:
                segs = [
                    TranscriptSegment(
                        start_sec=float(s["start"]) if s.get("start") is not None else None,
                        end_sec=float(s["end"]) if s.get("end") is not None else None,
                        text=str(s.get("text") or ""),
                    )
                    for s in payload["segments"]
                ]
                return _group_segments_into_chunks(segs)
            plain = str(payload.get("text") or "").strip()
            return _group_segments_into_chunks([TranscriptSegment(None, None, plain)]) if plain else []

        raise RuntimeError("Whisper transcription provider is disabled.")

    def _ocr_pdf_file(self, path: Path, cfg: dict[str, Any]) -> list[tuple[int, str]]:
        if self._ocr_override is not None:
            return self._ocr_override(path)

        try:
            import pypdfium2 as pdfium  # type: ignore[import-not-found]
            import pytesseract  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("Install OCR dependencies via `uv sync --extra ocr` and ensure Tesseract is on PATH.") from exc

        max_pages = max(1, min(int(cfg.get("ocr_max_pages") or 50), 500))
        lang = str(cfg.get("ocr_language") or "eng").strip() or "eng"
        pages_out: list[tuple[int, str]] = []
        pdf = pdfium.PdfDocument(str(path))
        try:
            page_count = min(len(pdf), max_pages)
            for idx in range(page_count):
                if self._active_cancel.is_set():
                    break
                page = pdf[idx]
                bitmap = page.render(scale=2.0)
                pil_img = bitmap.to_pil()
                text = pytesseract.image_to_string(pil_img, lang=lang).strip()
                if text:
                    pages_out.append((idx + 1, text))
        finally:
            pdf.close()
        return pages_out

    def _ocr_image_file(self, path: Path, cfg: dict[str, Any]) -> str:
        if self._ocr_override is not None:
            pages = self._ocr_override(path)
            return "\n\n".join(txt.strip() for _, txt in pages if txt and txt.strip()).strip()

        lang = str(cfg.get("ocr_language") or "eng").strip() or "eng"
        # Prefer pytesseract + EXIF transpose if installed, else call tesseract CLI directly on PATH
        try:
            import pytesseract  # type: ignore[import-not-found]
            from PIL import Image, ImageOps

            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                return pytesseract.image_to_string(im, lang=lang).strip()
        except ImportError:
            pass

        exe = shutil.which("tesseract")
        if not exe:
            raise RuntimeError("Image OCR requires Tesseract installed on PATH.")
        res = subprocess.run(
            [exe, str(path.resolve()), "stdout", "-l", lang],
            capture_output=True,
            timeout=60,
            check=True,
        )
        return res.stdout.decode("utf-8", errors="replace").strip()

    def _execute_transcription(self, task: _EnrichTask) -> None:
        cfg = self.get_config()
        with self.db.read() as conn:
            if task.item_ids:
                placeholders = ",".join("?" for _ in task.item_ids)
                candidates = [
                    dict(r)
                    for r in conn.execute(
                        f"""
                        SELECT id, title, canonical_path, content_type
                        FROM items
                        WHERE id IN ({placeholders})
                          AND availability = 'available'
                          AND content_type IN ('audio', 'video')
                        """,
                        task.item_ids,
                    ).fetchall()
                ]
            else:
                candidates = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT i.id, i.title, i.canonical_path, i.content_type
                        FROM items i
                        WHERE i.content_type IN ('audio', 'video')
                          AND i.availability = 'available'
                          AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.item_id = i.id)
                        ORDER BY i.imported_at DESC
                        LIMIT ?
                        """,
                        (task.limit,),
                    ).fetchall()
                ]

        total = len(candidates)
        self.jobs.update(
            task.job_id,
            status="running",
            payload_patch={
                "progress_total": total,
                "progress_done": 0,
                "message": f"Transcribing {total} media item(s)...",
            },
        )
        if total == 0:
            self.jobs.update(
                task.job_id,
                status="completed",
                payload_patch={
                    "progress_total": 0,
                    "progress_done": 0,
                    "message": "No untranscribed audio/video items found.",
                    "stats": {"transcribed": 0, "failed": 0, "chunks_created": 0},
                },
            )
            return

        transcribed = 0
        failed = 0
        chunks_created = 0
        for idx, item in enumerate(candidates, 1):
            if self._active_cancel.is_set() or self._stop_event.is_set():
                self.jobs.update(
                    task.job_id,
                    status="cancelled",
                    payload_patch={
                        "progress_done": idx - 1,
                        "message": f"Cancelled after {transcribed} item(s).",
                        "stats": {"transcribed": transcribed, "failed": failed, "chunks_created": chunks_created},
                    },
                )
                return

            file_path = Path(item["canonical_path"])
            if not file_path.is_file():
                failed += 1
                self.jobs.update(task.job_id, payload_patch={"progress_done": idx})
                continue

            try:
                chunk_rows = self._transcribe_file(file_path, cfg)
                word_count = sum(len(c["text"].split()) for c in chunk_rows)
                now = utc_now_iso()
                with self.db.write() as conn:
                    conn.execute("DELETE FROM chunks WHERE item_id = ?", (item["id"],))
                    for c_idx, ch in enumerate(chunk_rows):
                        conn.execute(
                            """
                            INSERT INTO chunks (item_id, chunk_index, locator, text, start_time_sec, end_time_sec)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item["id"],
                                c_idx,
                                ch["locator"],
                                ch["text"],
                                ch["start_time_sec"],
                                ch["end_time_sec"],
                            ),
                        )
                    conn.execute(
                        """
                        UPDATE items
                        SET extraction_status = 'ready',
                            word_count = ?,
                            warning = '',
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (word_count, now, item["id"]),
                    )
                    rebuild_item_fts(conn, item["id"])
                transcribed += 1
                chunks_created += len(chunk_rows)
            except Exception as exc:
                logger.warning("Transcription failed for %s: %s", item["id"], exc)
                failed += 1

            self.jobs.update(
                task.job_id,
                payload_patch={
                    "progress_done": idx,
                    "message": f"Transcribed {transcribed}/{total} media items ({failed} failed)",
                },
            )

        self.jobs.update(
            task.job_id,
            status="completed",
            payload_patch={
                "progress_done": total,
                "message": f"Completed: transcribed {transcribed} media item(s) ({chunks_created} chunks, {failed} failed).",
                "stats": {"transcribed": transcribed, "failed": failed, "chunks_created": chunks_created},
            },
        )

    def _execute_ocr(self, task: _EnrichTask) -> None:
        cfg = self.get_config()
        photo_exts_sql = ",".join(f"'{e}'" for e in sorted(PHOTO_EXTENSIONS))
        with self.db.read() as conn:
            if task.item_ids:
                placeholders = ",".join("?" for _ in task.item_ids)
                candidates = [
                    dict(r)
                    for r in conn.execute(
                        f"""
                        SELECT id, title, canonical_path, extension, content_type
                        FROM items
                        WHERE id IN ({placeholders})
                          AND availability = 'available'
                          AND (lower(extension) = '.pdf' OR lower(extension) IN ({photo_exts_sql}) OR content_type = 'photo')
                        """,
                        task.item_ids,
                    ).fetchall()
                ]
            elif task.target == "images":
                candidates = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT i.id, i.title, i.canonical_path, i.extension, i.content_type
                        FROM items i
                        WHERE i.content_type = 'photo'
                          AND i.availability = 'available'
                          AND NOT EXISTS (
                              SELECT 1 FROM chunks c
                              WHERE c.item_id = i.id AND lower(c.locator) LIKE '%ocr%'
                          )
                        ORDER BY i.imported_at DESC
                        LIMIT ?
                        """,
                        (task.limit,),
                    ).fetchall()
                ]
            elif task.target == "all":
                candidates = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT i.id, i.title, i.canonical_path, i.extension, i.content_type
                        FROM items i
                        WHERE i.availability = 'available'
                          AND (
                              (
                                  lower(i.extension) = '.pdf'
                                  AND (
                                      lower(COALESCE(i.warning, '')) LIKE '%ocr%'
                                      OR (i.word_count = 0 AND i.extraction_status IN ('metadata_only', 'partial'))
                                  )
                              )
                              OR (
                                  i.content_type = 'photo'
                                  AND NOT EXISTS (
                                      SELECT 1 FROM chunks c
                                      WHERE c.item_id = i.id AND lower(c.locator) LIKE '%ocr%'
                                  )
                              )
                          )
                        ORDER BY i.imported_at DESC
                        LIMIT ?
                        """,
                        (task.limit,),
                    ).fetchall()
                ]
            else:
                candidates = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT id, title, canonical_path, extension, content_type
                        FROM items
                        WHERE lower(extension) = '.pdf'
                          AND availability = 'available'
                          AND (
                              lower(COALESCE(warning, '')) LIKE '%ocr%'
                              OR (word_count = 0 AND extraction_status IN ('metadata_only', 'partial'))
                          )
                        ORDER BY imported_at DESC
                        LIMIT ?
                        """,
                        (task.limit,),
                    ).fetchall()
                ]

        total = len(candidates)
        self.jobs.update(
            task.job_id,
            status="running",
            payload_patch={
                "progress_total": total,
                "progress_done": 0,
                "message": f"Running local OCR on {total} item(s)...",
            },
        )
        if total == 0:
            self.jobs.update(
                task.job_id,
                status="completed",
                payload_patch={
                    "progress_total": 0,
                    "progress_done": 0,
                    "message": "No items needing OCR were found.",
                    "stats": {"ocr_completed": 0, "failed": 0, "pages_extracted": 0},
                },
            )
            return

        done_count = 0
        failed = 0
        pages_extracted = 0
        for idx, item in enumerate(candidates, 1):
            if self._active_cancel.is_set() or self._stop_event.is_set():
                self.jobs.update(
                    task.job_id,
                    status="cancelled",
                    payload_patch={
                        "progress_done": idx - 1,
                        "message": f"Cancelled after {done_count} item(s).",
                        "stats": {"ocr_completed": done_count, "failed": failed, "pages_extracted": pages_extracted},
                    },
                )
                return

            file_path = Path(item["canonical_path"])
            if not file_path.is_file():
                failed += 1
                self.jobs.update(task.job_id, payload_patch={"progress_done": idx})
                continue

            is_pdf = str(item.get("extension") or "").lower() == ".pdf"
            try:
                now = utc_now_iso()
                if is_pdf:
                    pages = self._ocr_pdf_file(file_path, cfg)
                    word_count = sum(len(txt.split()) for _, txt in pages)
                    with self.db.write() as conn:
                        conn.execute("DELETE FROM chunks WHERE item_id = ?", (item["id"],))
                        for c_idx, (page_num, txt) in enumerate(pages):
                            conn.execute(
                                """
                                INSERT INTO chunks (item_id, chunk_index, locator, text, start_time_sec, end_time_sec)
                                VALUES (?, ?, ?, ?, NULL, NULL)
                                """,
                                (item["id"], c_idx, f"Page {page_num} (OCR)", txt),
                            )
                        conn.execute(
                            """
                            UPDATE items
                            SET extraction_status = 'ready',
                                word_count = ?,
                                warning = '',
                                updated_at = ?
                            WHERE id = ?
                            """,
                            (word_count, now, item["id"]),
                        )
                        rebuild_item_fts(conn, item["id"])
                    done_count += 1
                    pages_extracted += len(pages)
                else:
                    # Image OCR: keep existing Metadata chunk and add/replace the Image OCR chunk!
                    ocr_text = self._ocr_image_file(file_path, cfg)
                    with self.db.write() as conn:
                        conn.execute(
                            "DELETE FROM chunks WHERE item_id = ? AND lower(locator) LIKE '%ocr%'",
                            (item["id"],),
                        )
                        next_idx_row = conn.execute(
                            "SELECT COALESCE(MAX(chunk_index), -1) + 1 FROM chunks WHERE item_id = ?",
                            (item["id"],),
                        ).fetchone()
                        next_idx = int(next_idx_row[0]) if next_idx_row else 0
                        chunk_text = ocr_text or "(No readable text detected by OCR)"
                        conn.execute(
                            """
                            INSERT INTO chunks (item_id, chunk_index, locator, text, start_time_sec, end_time_sec)
                            VALUES (?, ?, ?, ?, NULL, NULL)
                            """,
                            (item["id"], next_idx, "Image OCR (Tesseract, unverified transcription)", chunk_text),
                        )
                        total_words = sum(
                            len(str(r["text"]).split())
                            for r in conn.execute("SELECT text FROM chunks WHERE item_id = ?", (item["id"],)).fetchall()
                        )
                        conn.execute(
                            """
                            UPDATE items
                            SET extraction_status = 'ready',
                                word_count = ?,
                                updated_at = ?
                            WHERE id = ?
                            """,
                            (total_words, now, item["id"]),
                        )
                        rebuild_item_fts(conn, item["id"])
                    done_count += 1
                    if ocr_text:
                        pages_extracted += 1
            except Exception as exc:
                logger.warning("OCR failed for %s: %s", item["id"], exc)
                failed += 1

            self.jobs.update(
                task.job_id,
                payload_patch={
                    "progress_done": idx,
                    "message": f"OCR completed on {done_count}/{total} item(s) ({failed} failed)",
                },
            )

        self.jobs.update(
            task.job_id,
            status="completed",
            payload_patch={
                "progress_done": total,
                "message": f"Completed OCR on {done_count} item(s) ({pages_extracted} page/image texts extracted, {failed} failed).",
                "stats": {"ocr_completed": done_count, "failed": failed, "pages_extracted": pages_extracted},
            },
        )
