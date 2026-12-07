"""Hybrid search and background sqlite-vec embedder package."""

from lifescribe.search.embedder import EmbeddingManager, fastembed_available
from lifescribe.search.hybrid import HybridSearchEngine

__all__ = ["EmbeddingManager", "HybridSearchEngine", "fastembed_available"]
