"""Phase 3 tests: sqlite-vec background embedding, RRF hybrid recall, structured pre-filtering, and per-item diversity."""

from __future__ import annotations

import math
from pathlib import Path

from lifescribe.config import resolve_storage_config
from lifescribe.db.connection import Database
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.ingest.scanner import ScanManager
from lifescribe.search.embedder import EmbeddingManager
from lifescribe.search.hybrid import HybridSearchEngine


def _semantic_toy_embed(texts: list[str]) -> list[list[float]]:
    """Deterministic 4-dim semantic toy embedder mapping concept synonyms onto orthogonal axes."""
    vectors: list[list[float]] = []
    for raw in texts:
        low = raw.lower()
        # Axis 0: medical/kidney/renal, Axis 1: travel/paris/seine, Axis 2: finance/tax, Axis 3: woodworking
        v = [
            1.0 if any(w in low for w in ("kidney", "renal", "nephrology", "cholesterol", "medical")) else 0.05,
            1.0 if any(w in low for w in ("paris", "seine", "croissant", "eiffel", "france")) else 0.05,
            1.0 if any(w in low for w in ("tax", "budget", "invoice", "quicken", "finance")) else 0.05,
            1.0 if any(w in low for w in ("walnut", "woodworking", "dovetail", "carpentry")) else 0.05,
        ]
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        vectors.append([x / norm for x in v])
    return vectors


def test_hybrid_rrf_semantic_recall_and_per_item_diversity(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "Health").mkdir(parents=True)
    (vault / "Travel").mkdir(parents=True)
    (vault / "Work").mkdir(parents=True)

    # Doc with NO lexical overlap with "kidney doctor", only semantic synonym "nephrology / renal"
    (vault / "Health" / "clinic_note.txt").write_text(
        "Annual nephrology follow-up: renal function markers are completely normal.",
        encoding="utf-8",
    )
    # Large multi-chunk travel journal (to verify max 3 chunks per item diversity)
    big_lines = [f"Entry {i}: Walking along the Seine in Paris eating fresh croissants." for i in range(1, 200)]
    (vault / "Travel" / "huge_paris_journal.txt").write_text("\n".join(big_lines), encoding="utf-8")
    (vault / "Travel" / "short_paris_postcard.txt").write_text(
        "Quick postcard from Paris near the Eiffel Tower!", encoding="utf-8"
    )
    (vault / "Work" / "tax_summary.txt").write_text("Quarterly tax estimate for consulting.", encoding="utf-8")

    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path, load_vec=True)
    assert db.vec_available is True

    sources = SourcesRepository(db)
    src = sources.create(
        name="Test",
        root_path=str(vault),
        folder_domain_map={"Health": "Health", "Travel": "Location", "Work": "Finance"},
    )
    scanner = ScanManager(storage, db)
    embedder = EmbeddingManager(storage, db, embed_override=_semantic_toy_embed)
    try:
        scanner.scan_source_sync(src["id"])

        # Embed all pending chunks into sqlite-vec
        emb_job = embedder.embed_pending_sync()
        assert emb_job["status"] == "completed"
        assert emb_job["payload"]["chunks_embedded"] >= 4
        st = embedder.get_status()
        assert st["vector_count"] >= 4
        assert st["items_ready"] == 4

        engine = HybridSearchEngine(db, embedder=embedder)

        # 1. Semantic recall where lexical FTS5 alone has zero hits ("kidney" vs "renal/nephrology")
        lex_only = engine.search("kidney", use_semantic=False)
        assert lex_only["total_returned"] == 0

        hyb = engine.search("kidney", domain="Health", use_semantic=True)
        assert hyb["semantic_used"] is True
        assert hyb["mode"] == "hybrid_rrf"
        assert hyb["total_returned"] == 1
        assert hyb["hits"][0]["title"] == "clinic_note"
        assert "semantic" in hyb["hits"][0]["match_sources"]

        # 2. Structured pre-filter excludes wrong domain even for semantic match
        hyb_wrong_dom = engine.search("kidney", domain="Finance", use_semantic=True)
        assert hyb_wrong_dom["total_returned"] == 0

        # 3. Per-item diversity cap (max 3 chunks per item) ensures short_paris_postcard is NOT crowded out!
        paris_res = engine.search("Paris", limit=10, max_per_item=3, use_semantic=True)
        titles = [h["title"] for h in paris_res["hits"]]
        assert titles.count("huge_paris_journal") <= 3
        assert "short_paris_postcard" in titles
    finally:
        embedder.close()
        scanner.close()
