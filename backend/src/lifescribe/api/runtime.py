"""Live application runtime container supporting hot storage switches, WAL-safe migrations, embeddings, and chat."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from lifescribe.classify.ai_suggest import AIClassificationService
from lifescribe.config import (
    StorageConfig,
    close_file_loggers,
    configure_logging,
    migrate_data_dir,
    resolve_storage_config,
    switch_data_dir,
)
from lifescribe.db.connection import Database
from lifescribe.db.repositories.analytics import AnalyticsRepository
from lifescribe.db.repositories.chat import ChatRepository
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.db.repositories.jobs import JobsRepository
from lifescribe.db.repositories.rules import RulesRepository
from lifescribe.db.repositories.settings import SettingsRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.enrich.worker import EnrichmentManager
from lifescribe.extractors.registry import ExtractorRegistry
from lifescribe.ingest.scanner import ScanManager
from lifescribe.ingest.watcher import FileWatcherManager
from lifescribe.llm.client import LLMClient
from lifescribe.llm.orchestrator import ChatOrchestrator
from lifescribe.search.embedder import EmbeddingManager
from lifescribe.search.hybrid import HybridSearchEngine
from lifescribe.tools.archive_tools import ArchiveToolService


class AppRuntime:
    """Holds live storage config, Database, ExtractorRegistry, ScanManager, Embedder, Hybrid Search, and Chat."""

    def __init__(
        self,
        explicit_data_dir: Path | str | None = None,
        bootstrap_path: Path | None = None,
        *,
        llm_transport: httpx.AsyncBaseTransport | None = None,
        embed_override: Callable[[list[str]], list[list[float]]] | None = None,
        transcribe_override: Callable[[Path], list[dict[str, Any]]] | None = None,
        ocr_override: Callable[[Path], list[tuple[int, str]]] | None = None,
        enable_watcher: bool = True,
        watch_debounce_override: float | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._bootstrap_path = bootstrap_path
        self._llm_transport = llm_transport
        self._embed_override = embed_override
        self._transcribe_override = transcribe_override
        self._ocr_override = ocr_override
        self._enable_watcher = enable_watcher
        self._watch_debounce_override = watch_debounce_override
        self.registry = ExtractorRegistry()
        cfg = resolve_storage_config(explicit_data_dir=explicit_data_dir, bootstrap_path=bootstrap_path)
        self._init_services(cfg)

    def _init_services(self, cfg: StorageConfig) -> None:
        cfg.ensure_layout()
        configure_logging(cfg.logs_dir)
        self.storage = cfg
        self.db = Database(cfg.db_path, load_vec=True)
        self.sources = SourcesRepository(self.db)
        self.items = ItemsRepository(self.db)
        self.analytics = AnalyticsRepository(self.db)
        self.rules = RulesRepository(self.db)
        self.jobs = JobsRepository(self.db)
        self.settings = SettingsRepository(self.db)
        self.chat_repo = ChatRepository(self.db)
        self.scanner = ScanManager(cfg, self.db, registry=self.registry)
        self.watcher = FileWatcherManager(
            self.db,
            self.scanner,
            enabled=self._enable_watcher,
            debounce_override=self._watch_debounce_override,
        )
        self.llm = LLMClient(cfg, self.db, transport=self._llm_transport)
        self.embedder = EmbeddingManager(
            cfg,
            self.db,
            api_key_getter=self.llm.get_api_key,
            embed_override=self._embed_override,
        )
        self.hybrid = HybridSearchEngine(self.db, embedder=self.embedder)
        self.tools = ArchiveToolService(
            self.db,
            self.hybrid,
            items_repo=self.items,
            analytics_repo=self.analytics,
        )
        self.orchestrator = ChatOrchestrator(chat_repo=self.chat_repo, tools=self.tools, llm=self.llm)
        self.ai_triage = AIClassificationService(self.db, self.llm)
        self.enrichment = EnrichmentManager(
            cfg,
            self.db,
            api_key_getter=self.llm.get_api_key,
            transcribe_override=self._transcribe_override,
            ocr_override=self._ocr_override,
        )

    def _pause_all_workers(self) -> None:
        if getattr(self, "watcher", None) is not None:
            self.watcher.pause()
        if getattr(self, "scanner", None) is not None:
            self.scanner.pause()
        if getattr(self, "embedder", None) is not None:
            self.embedder.pause()
        if getattr(self, "enrichment", None) is not None:
            self.enrichment.pause()

    def _resume_all_workers(self) -> None:
        if getattr(self, "scanner", None) is not None:
            self.scanner.resume()
        if getattr(self, "watcher", None) is not None:
            self.watcher.resume()
        if getattr(self, "embedder", None) is not None:
            self.embedder.resume()
        if getattr(self, "enrichment", None) is not None:
            self.enrichment.resume()

    def reload_storage(self, new_cfg: StorageConfig) -> None:
        with self._lock:
            if getattr(self, "watcher", None) is not None:
                self.watcher.close()
            if getattr(self, "enrichment", None) is not None:
                self.enrichment.close()
            if getattr(self, "embedder", None) is not None:
                self.embedder.close()
            if getattr(self, "scanner", None) is not None:
                self.scanner.close()
            close_file_loggers()
            self._init_services(new_cfg)

    def switch_storage(self, target_dir: str | Path) -> StorageConfig:
        with self._lock:
            new_cfg = switch_data_dir(target_dir, bootstrap_path=self._bootstrap_path)
            self.reload_storage(new_cfg)
            return self.storage

    def migrate_storage(self, target_dir: str | Path) -> tuple[StorageConfig, dict[str, Any]]:
        with self._lock:
            new_cfg, summary = migrate_data_dir(
                self.storage,
                target_dir,
                pause_workers=self._pause_all_workers,
                resume_workers=self._resume_all_workers,
                bootstrap_path=self._bootstrap_path,
            )
            self.reload_storage(new_cfg)
            return self.storage, summary

    def close(self) -> None:
        with self._lock:
            if getattr(self, "watcher", None) is not None:
                self.watcher.close()
            if getattr(self, "enrichment", None) is not None:
                self.enrichment.close()
            if getattr(self, "embedder", None) is not None:
                self.embedder.close()
            if getattr(self, "scanner", None) is not None:
                self.scanner.close()
            close_file_loggers()
