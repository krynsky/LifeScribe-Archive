"""Background sqlite-vec embedder supporting local ONNX (fastembed) and OpenAI-compatible /v1/embeddings."""

from __future__ import annotations

import logging
import queue
import struct
import threading
from collections.abc import Callable
from typing import Any

import httpx

from lifescribe.config import StorageConfig
from lifescribe.db.connection import Database
from lifescribe.db.repositories.jobs import JobsRepository
from lifescribe.db.repositories.settings import SettingsRepository
from lifescribe.llm.privacy import validate_endpoint

logger = logging.getLogger(__name__)

DEFAULT_FASTEMBED_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_SETTINGS_KEY = "embedding_config"
EMBEDDING_META_KEY = "embedding_meta"

DEFAULT_EMBEDDING_CONFIG: dict[str, Any] = {
    "provider": "none",  # "none" | "fastembed" | "openai_compatible"
    "model": DEFAULT_FASTEMBED_MODEL,
    "base_url": "http://127.0.0.1:11434/v1",
    "allow_lan": True,
    "allow_cloud": False,
}


def serialize_f32(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def fastembed_available() -> bool:
    try:
        import fastembed  # noqa: F401

        return True
    except ImportError:
        return False


class EmbeddingManager:
    """Non-blocking background embedder writing cosine vectors to sqlite-vec chunk_vectors."""

    def __init__(
        self,
        storage: StorageConfig,
        db: Database,
        *,
        api_key_getter: Callable[[], str] | None = None,
        embed_override: Callable[[list[str]], list[list[float]]] | None = None,
    ) -> None:
        self.storage = storage
        self.db = db
        self.settings_repo = SettingsRepository(db)
        self.jobs_repo = JobsRepository(db)
        self._api_key_getter = api_key_getter
        self._embed_override = embed_override

        self._fastembed_cache: tuple[str, Any] | None = None
        self._queue: queue.Queue[tuple[str, bool] | None] = queue.Queue()
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._idle_event = threading.Event()
        self._idle_event.set()
        self._stopped = False

        self._worker = threading.Thread(target=self._worker_loop, name="lifescribe-embedder", daemon=True)
        self._worker.start()

    def pause(self, timeout: float = 15.0) -> None:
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

    def get_config(self) -> dict[str, Any]:
        stored = self.settings_repo.get(EMBEDDING_SETTINGS_KEY)
        cfg = dict(DEFAULT_EMBEDDING_CONFIG)
        if isinstance(stored, dict):
            cfg.update(stored)
        return cfg

    def save_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        cfg = self.get_config()
        provider = str(patch.get("provider", cfg["provider"])).strip()
        if provider not in ("none", "fastembed", "openai_compatible"):
            raise ValueError(f"Unsupported embedding provider: {provider}")
        cfg["provider"] = provider
        if "model" in patch and patch["model"] is not None:
            cfg["model"] = str(patch["model"]).strip() or DEFAULT_FASTEMBED_MODEL
        if "base_url" in patch and patch["base_url"] is not None:
            cfg["base_url"] = str(patch["base_url"]).strip()
        if "allow_lan" in patch and patch["allow_lan"] is not None:
            cfg["allow_lan"] = bool(patch["allow_lan"])
        if "allow_cloud" in patch and patch["allow_cloud"] is not None:
            cfg["allow_cloud"] = bool(patch["allow_cloud"])

        if provider == "openai_compatible":
            validate_endpoint(cfg["base_url"], allow_lan=cfg["allow_lan"], allow_cloud=cfg["allow_cloud"])

        self.settings_repo.set_many({EMBEDDING_SETTINGS_KEY: cfg})
        return cfg

    def get_meta(self) -> dict[str, Any]:
        stored = self.settings_repo.get(EMBEDDING_META_KEY)
        return stored if isinstance(stored, dict) else {}

    def get_status(self) -> dict[str, Any]:
        cfg = self.get_config()
        meta = self.get_meta()
        with self.db.read() as conn:
            counts = {
                r["embedding_status"]: int(r["cnt"])
                for r in conn.execute(
                    "SELECT embedding_status, COUNT(*) AS cnt FROM items GROUP BY embedding_status"
                ).fetchall()
            }
            vec_table_exists = bool(
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'"
                ).fetchone()
            )
            vec_count = 0
            if vec_table_exists and self.db.vec_available:
                try:
                    vec_count = int(conn.execute("SELECT COUNT(*) FROM chunk_vectors").fetchone()[0])
                except Exception:
                    vec_count = 0

        return {
            "config": cfg,
            "meta": meta,
            "vec_available": self.db.vec_available,
            "fastembed_available": fastembed_available(),
            "vector_count": vec_count,
            "items_ready": counts.get("ready", 0),
            "items_pending": counts.get("pending", 0),
            "items_failed": counts.get("failed", 0),
            "items_skipped": counts.get("skipped", 0),
        }

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of strings using configured provider (or injected test override)."""
        if not texts:
            return []
        if self._embed_override is not None:
            return self._embed_override(texts)

        cfg = self.get_config()
        provider = cfg["provider"]
        if provider == "none":
            raise ValueError("Semantic embeddings are disabled. Choose 'fastembed' or 'openai_compatible' in Settings.")

        if provider == "fastembed":
            try:
                from fastembed import TextEmbedding  # type: ignore[import-untyped]
            except ImportError as exc:
                raise ValueError(
                    "Local ONNX embedder ('fastembed') is not installed. Install it via `uv sync --extra embeddings` "
                    "or configure an OpenAI-compatible embeddings endpoint (e.g. Ollama)."
                ) from exc
            model_name = cfg["model"] or DEFAULT_FASTEMBED_MODEL
            if self._fastembed_cache is None or self._fastembed_cache[0] != model_name:
                self.storage.models_dir.mkdir(parents=True, exist_ok=True)
                embedder = TextEmbedding(model_name=model_name, cache_dir=str(self.storage.models_dir))
                self._fastembed_cache = (model_name, embedder)
            vectors = list(self._fastembed_cache[1].embed(texts))
            return [[float(x) for x in v] for v in vectors]

        # OpenAI-compatible /v1/embeddings (Ollama / LM Studio / opt-in cloud)
        ep = validate_endpoint(cfg["base_url"], allow_lan=cfg["allow_lan"], allow_cloud=cfg["allow_cloud"])
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key_getter:
            key = self._api_key_getter()
            if key:
                headers["Authorization"] = f"Bearer {key}"
        try:
            with httpx.Client(timeout=60.0, follow_redirects=False, trust_env=False) as client:
                resp = client.post(
                    f"{ep.base_url}/embeddings",
                    headers=headers,
                    json={"model": cfg["model"], "input": texts},
                )
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ValueError(f"Embedding request failed ({type(exc).__name__}): {exc}") from None

        data = payload.get("data") or []
        if len(data) != len(texts):
            raise ValueError("Embedding endpoint returned an unexpected number of vectors.")
        data_sorted = sorted(data, key=lambda d: int(d.get("index", 0)))
        return [[float(x) for x in row["embedding"]] for row in data_sorted]

    def _ensure_vec_table(self, dim: int, provider: str, model: str, force_rebuild: bool = False) -> None:
        if not self.db.vec_available:
            raise ValueError("sqlite-vec extension is not available in this SQLite environment.")
        meta = self.get_meta()
        needs_recreate = (
            force_rebuild
            or meta.get("dimension") != dim
            or meta.get("model") != model
            or meta.get("provider") != provider
        )
        with self.db.write() as conn:
            exists = bool(
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'"
                ).fetchone()
            )
            if exists and needs_recreate:
                conn.execute("DROP TABLE chunk_vectors")
                conn.execute("UPDATE items SET embedding_status = 'pending'")
                exists = False
            if not exists:
                conn.execute(
                    f"CREATE VIRTUAL TABLE chunk_vectors USING vec0("
                    f"chunk_id INTEGER PRIMARY KEY, "
                    f"embedding float[{int(dim)}] distance_metric=cosine)"
                )
        self.settings_repo.set_many(
            {EMBEDDING_META_KEY: {"provider": provider, "model": model, "dimension": int(dim)}}
        )

    def enqueue_embed(self, *, force_rebuild: bool = False) -> dict[str, Any]:
        cfg = self.get_config()
        if self._embed_override is None and cfg["provider"] == "none":
            raise ValueError("Choose an embedding provider (Local ONNX fastembed or OpenAI-compatible) before indexing vectors.")
        job = self.jobs_repo.create(
            "embed",
            payload={
                "provider": cfg["provider"],
                "model": cfg["model"],
                "force_rebuild": force_rebuild,
                "items_total": 0,
                "items_done": 0,
                "chunks_embedded": 0,
                "failed": 0,
            },
            status="queued",
        )
        with self._lock:
            self._cancel_events[job["id"]] = threading.Event()
        self._queue.put((job["id"], force_rebuild))
        return job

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
            job_id, force_rebuild = task
            self._idle_event.clear()
            try:
                self.embed_pending_sync(force_rebuild=force_rebuild, job_id=job_id)
            except Exception as exc:
                logger.exception("Embedding job %s failed", job_id)
                self.jobs_repo.update(job_id, status="failed", payload_patch={"error": str(exc)})
            finally:
                with self._lock:
                    self._cancel_events.pop(job_id, None)
                self._idle_event.set()
                self._queue.task_done()

    def embed_pending_sync(self, *, force_rebuild: bool = False, job_id: str | None = None) -> dict[str, Any]:
        cfg = self.get_config()
        if job_id is None:
            job = self.jobs_repo.create(
                "embed",
                payload={"provider": cfg["provider"], "model": cfg["model"], "force_rebuild": force_rebuild},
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

        if force_rebuild:
            with self.db.write() as conn:
                conn.execute("UPDATE items SET embedding_status = 'pending'")

        with self.db.read() as conn:
            pending_items = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, title, domain, user_notes FROM items WHERE embedding_status IN ('pending', 'failed') ORDER BY updated_at DESC"
                ).fetchall()
            ]

        stats = {
            "provider": cfg["provider"],
            "model": cfg["model"],
            "force_rebuild": force_rebuild,
            "items_total": len(pending_items),
            "items_done": 0,
            "chunks_embedded": 0,
            "failed": 0,
        }
        self.jobs_repo.update(job_id, payload_patch=stats)

        if not pending_items:
            self.jobs_repo.update(job_id, status="completed", payload_patch=stats)
            return self.jobs_repo.get(job_id) or stats

        vec_initialized = False
        for idx, item in enumerate(pending_items, 1):
            if cancel_event.is_set() or self._stopped:
                self.jobs_repo.update(job_id, status="cancelled", payload_patch=stats)
                return self.jobs_repo.get(job_id) or stats
            self._pause_event.wait()

            with self.db.read() as conn:
                chunks = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT id, locator, text FROM chunks WHERE item_id = ? ORDER BY chunk_index ASC",
                        (item["id"],),
                    ).fetchall()
                ]

            if not chunks:
                with self.db.write() as conn:
                    conn.execute("UPDATE items SET embedding_status = 'skipped' WHERE id = ?", (item["id"],))
                stats["items_done"] = idx
                continue

            texts = [f"{item['title']} ({item['domain']}) [{c['locator']}]: {c['text'][:2000]}" for c in chunks]
            try:
                vectors = self.embed_texts(texts)
                if not vectors:
                    continue
                if not vec_initialized:
                    self._ensure_vec_table(
                        len(vectors[0]),
                        cfg["provider"],
                        cfg["model"],
                        force_rebuild=force_rebuild,
                    )
                    vec_initialized = True

                with self.db.write() as conn:
                    for ch, vec in zip(chunks, vectors, strict=True):
                        conn.execute("DELETE FROM chunk_vectors WHERE chunk_id = ?", (ch["id"],))
                        conn.execute(
                            "INSERT INTO chunk_vectors (chunk_id, embedding) VALUES (?, ?)",
                            (ch["id"], serialize_f32(vec)),
                        )
                    conn.execute("UPDATE items SET embedding_status = 'ready' WHERE id = ?", (item["id"],))
                stats["chunks_embedded"] += len(chunks)
            except Exception as exc:
                logger.warning("Failed embedding item %s: %s", item["id"], exc)
                with self.db.write() as conn:
                    conn.execute("UPDATE items SET embedding_status = 'failed' WHERE id = ?", (item["id"],))
                stats["failed"] += 1
                # If the very first item fails due to misconfigured provider, abort cleanly
                if not vec_initialized and idx == 1:
                    self.jobs_repo.update(job_id, status="failed", payload_patch={**stats, "error": str(exc)})
                    return self.jobs_repo.get(job_id) or stats

            stats["items_done"] = idx
            if idx % 5 == 0:
                self.jobs_repo.update(job_id, payload_patch=stats)

        self.jobs_repo.update(job_id, status="completed", payload_patch=stats)
        return self.jobs_repo.get(job_id) or stats
