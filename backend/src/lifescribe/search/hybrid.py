"""Hybrid Search Engine: Structured Pre-Filter + FTS5 BM25 + optional sqlite-vec Cosine RRF with per-item diversity."""

from __future__ import annotations

import logging
import re
from typing import Any

from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import build_fts_query, normalize_tag
from lifescribe.search.embedder import EmbeddingManager, serialize_f32

logger = logging.getLogger(__name__)

RRF_K = 60
MAX_CHUNKS_PER_ITEM = 3
MAX_COSINE_DISTANCE = 0.65  # cosine distance = 1 - similarity; require similarity >= 0.35

# Conversational / question stopwords stripped when strict FTS5 AND returns too few hits.
_QUERY_STOPWORDS = frozenset(
    {
        "a", "about", "all", "am", "an", "and", "any", "are", "as", "at", "be", "been", "being",
        "between", "both", "but", "by", "can", "could", "describe", "did", "do", "does", "during",
        "explain", "find", "for", "from", "get", "give", "had", "has", "have", "he", "her", "here",
        "him", "his", "how", "i", "if", "in", "into", "is", "it", "its", "just", "list", "me",
        "mine", "more", "most", "my", "no", "not", "of", "on", "or", "our", "out", "over",
        "please", "she", "should", "show", "some", "summarize", "summary", "tell", "than", "that",
        "the", "their", "them", "then", "there", "these", "they", "this", "those", "through", "to",
        "up", "us", "was", "we", "were", "what", "when", "where", "which", "who", "why", "will",
        "with", "would", "you", "your",
    }
)

# Generic archive/action terms that can be dropped in the relaxed OR tier if specific keywords exist.
_SOFT_QUERY_TERMS = frozenset(
    {
        "archive", "blog", "blogs", "document", "documents", "file", "files", "item", "items",
        "note", "notes", "post", "posts", "record", "records", "result", "results", "write",
        "written", "wrote",
    }
)


def _fts_token(word: str) -> str:
    return f'"{word}"*' if len(word) >= 2 else f'"{word}"'


def build_fts_query_tiers(raw_query: str) -> list[str]:
    """Return ordered FTS5 MATCH queries from strict AND -> stopword-stripped AND -> BM25 OR."""
    strict = build_fts_query(raw_query)
    if not strict:
        return []

    tiers: list[str] = [strict]
    phrases: list[str] = []
    words: list[str] = []
    for match in re.finditer(r'"([^"]+)"|([^\s"]+)', raw_query.strip()):
        phrase, word = match.group(1), match.group(2)
        if phrase:
            safe_phrase = re.sub(r"[^\w\s'-]", " ", phrase, flags=re.UNICODE).strip()
            if safe_phrase:
                phrases.append(f'"{safe_phrase}"')
        elif word:
            for part in re.findall(r"[\w]+", word, flags=re.UNICODE):
                low = part.lower()
                if low not in _QUERY_STOPWORDS and (len(part) >= 2 or part.isdigit()):
                    words.append(part)

    content_tokens = phrases + [_fts_token(w) for w in dict.fromkeys(words)]
    if content_tokens:
        tier_and = " AND ".join(content_tokens)
        if tier_and not in tiers:
            tiers.append(tier_and)

        specific_words = [w for w in dict.fromkeys(words) if w.lower() not in _SOFT_QUERY_TERMS]
        or_tokens = phrases + [_fts_token(w) for w in (specific_words or list(dict.fromkeys(words)))]
        if len(or_tokens) == 1:
            tier_single = or_tokens[0]
            if tier_single not in tiers:
                tiers.append(tier_single)
        elif len(or_tokens) >= 2:
            tier_or = " OR ".join(or_tokens)
            if tier_or not in tiers:
                tiers.append(tier_or)

    return tiers


class HybridSearchEngine:
    """Combines structured SQL filters, FTS5 lexical BM25, and optional sqlite-vec semantic vectors via RRF."""

    def __init__(self, db: Database, embedder: EmbeddingManager | None = None) -> None:
        self.db = db
        self.embedder = embedder

    def search(
        self,
        query: str,
        *,
        domain: str | None = None,
        content_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        country: str | None = None,
        city: str | None = None,
        tag: str | None = None,
        privacy_label: str | None = None,
        limit: int = 12,
        max_per_item: int = MAX_CHUNKS_PER_ITEM,
        use_semantic: bool = True,
    ) -> dict[str, Any]:
        """Run hybrid search returning diversified chunk hits with RRF scores and source provenance."""
        where_clauses: list[str] = []
        params: list[Any] = []

        if domain:
            where_clauses.append("i.domain = ?")
            params.append(domain)
        if content_type:
            where_clauses.append("i.content_type = ?")
            params.append(content_type)
        if privacy_label:
            where_clauses.append("i.privacy_label = ?")
            params.append(privacy_label)
        if date_from:
            where_clauses.append(
                """(
                    (i.primary_date IS NOT NULL AND substr(i.primary_date, 1, length(?)) >= ?)
                    OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = i.id AND substr(d.date_value, 1, length(?)) >= ?)
                )"""
            )
            params.extend([date_from, date_from, date_from, date_from])
        if date_to:
            where_clauses.append(
                """(
                    (i.primary_date IS NOT NULL AND substr(i.primary_date, 1, length(?)) <= ?)
                    OR EXISTS (SELECT 1 FROM item_dates d WHERE d.item_id = i.id AND substr(d.date_value, 1, length(?)) <= ?)
                )"""
            )
            params.extend([date_to, date_to, date_to, date_to])
        if country:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM item_locations l WHERE l.item_id = i.id AND lower(l.country) = lower(?))"
            )
            params.append(country)
        if city:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM item_locations l WHERE l.item_id = i.id AND lower(l.city) = lower(?))"
            )
            params.append(city)
        if tag:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM item_tags t WHERE t.item_id = i.id AND t.normalized_value = ?)"
            )
            params.append(normalize_tag(tag))

        where_sql = (" AND " + " AND ".join(where_clauses)) if where_clauses else ""
        candidate_k = max(limit * 5, 40)

        # 1. Lexical FTS5 BM25 pass (tiered: strict AND -> stopword-stripped AND -> relaxed BM25 OR)
        fts_ranks: dict[int, int] = {}
        fts_meta: dict[int, dict[str, Any]] = {}
        fts_tiers = build_fts_query_tiers(query)

        with self.db.read() as conn:
            for tier_q in fts_tiers:
                rows = conn.execute(
                    f"""
                    SELECT f.chunk_id,
                           f.item_id,
                           bm25(chunks_fts, 1.0, 2.5, 1.5, 1.2, 2.0) AS bm25_score,
                           snippet(chunks_fts, 0, '[', ']', '...', 24) AS snippet
                    FROM chunks_fts f
                    JOIN items i ON i.id = f.item_id
                    WHERE chunks_fts MATCH ? {where_sql}
                    ORDER BY bm25_score ASC
                    LIMIT ?
                    """,
                    [tier_q, *params, candidate_k],
                ).fetchall()
                for r in rows:
                    cid = int(r["chunk_id"])
                    if cid not in fts_ranks:
                        fts_ranks[cid] = len(fts_ranks) + 1
                        fts_meta[cid] = {"item_id": r["item_id"], "snippet": r["snippet"]}
                if fts_ranks:
                    break

            # 2. Optional Semantic Vector pass (sqlite-vec cosine distance)
            vec_ranks: dict[int, int] = {}
            semantic_used = False
            if (
                use_semantic
                and query.strip()
                and self.embedder is not None
                and self.db.vec_available
                and conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'"
                ).fetchone()
            ):
                cfg = self.embedder.get_config()
                if self.embedder._embed_override is not None or cfg["provider"] != "none":
                    try:
                        q_vecs = self.embedder.embed_texts([query.strip()])
                        if q_vecs:
                            q_blob = serialize_f32(q_vecs[0])
                            vrows = conn.execute(
                                """
                                SELECT chunk_id, distance
                                FROM chunk_vectors
                                WHERE embedding MATCH ? AND k = ?
                                ORDER BY distance ASC
                                """,
                                (q_blob, candidate_k),
                            ).fetchall()
                            # Filter out orthogonal/unrelated vectors and apply structured WHERE clauses
                            close_vrows = [vr for vr in vrows if float(vr["distance"]) <= MAX_COSINE_DISTANCE]
                            if close_vrows:
                                cids = [int(vr["chunk_id"]) for vr in close_vrows]
                                placeholders = ",".join("?" for _ in cids)
                                allowed = {
                                    int(ar["id"])
                                    for ar in conn.execute(
                                        f"""
                                        SELECT c.id
                                        FROM chunks c
                                        JOIN items i ON i.id = c.item_id
                                        WHERE c.id IN ({placeholders}) {where_sql}
                                        """,
                                        [*cids, *params],
                                    ).fetchall()
                                }
                                rank_num = 0
                                for vr in close_vrows:
                                    cid = int(vr["chunk_id"])
                                    if cid in allowed:
                                        rank_num += 1
                                        vec_ranks[cid] = rank_num
                                semantic_used = True
                    except Exception as exc:
                        logger.warning("Semantic vector pass skipped (%s): %s", type(exc).__name__, exc)

            # 3. Reciprocal Rank Fusion (RRF)
            all_cids = set(fts_ranks.keys()) | set(vec_ranks.keys())
            scored: list[tuple[float, int, list[str]]] = []
            for cid in all_cids:
                score = 0.0
                sources: list[str] = []
                if cid in fts_ranks:
                    score += 1.0 / (RRF_K + fts_ranks[cid])
                    sources.append("lexical")
                if cid in vec_ranks:
                    score += 1.0 / (RRF_K + vec_ranks[cid])
                    sources.append("semantic")
                scored.append((score, cid, sources))

            scored.sort(key=lambda t: (-t[0], t[1]))

            # Hydrate chunk + item rows and enforce max_per_item diversity
            real_cids = [cid for _s, cid, _src in scored if cid > 0]
            chunk_lookup: dict[int, dict[str, Any]] = {}
            if real_cids:
                placeholders = ",".join("?" for _ in real_cids)
                for row in conn.execute(
                    f"""
                    SELECT c.id AS chunk_id, c.item_id, c.locator, c.text, c.start_time_sec, c.end_time_sec,
                           i.title, i.domain, i.content_type, i.source_platform, i.primary_date,
                           i.primary_date_type, i.canonical_path, i.availability
                    FROM chunks c
                    JOIN items i ON i.id = c.item_id
                    WHERE c.id IN ({placeholders})
                    """,
                    real_cids,
                ).fetchall():
                    chunk_lookup[int(row["chunk_id"])] = dict(row)

            # Also handle synthetic chunk_id=0 FTS hits (metadata/unsupported inventory items with no chunks)
            zero_item_ids = [
                fts_meta[cid]["item_id"] for _s, cid, _src in scored if cid == 0 and cid in fts_meta
            ]
            zero_item_lookup: dict[str, dict[str, Any]] = {}
            if zero_item_ids:
                placeholders = ",".join("?" for _ in zero_item_ids)
                for row in conn.execute(
                    f"""
                    SELECT i.id AS item_id, i.title, i.domain, i.content_type, i.source_platform,
                           i.primary_date, i.primary_date_type, i.canonical_path, i.availability, i.user_notes
                    FROM items i
                    WHERE i.id IN ({placeholders})
                    """,
                    zero_item_ids,
                ).fetchall():
                    zero_item_lookup[row["item_id"]] = dict(row)

        hits: list[dict[str, Any]] = []
        per_item_counts: dict[str, int] = {}

        for rrf_score, cid, match_sources in scored:
            if cid > 0:
                data = chunk_lookup.get(cid)
                if not data:
                    continue
                iid = data["item_id"]
                if per_item_counts.get(iid, 0) >= max_per_item:
                    continue
                per_item_counts[iid] = per_item_counts.get(iid, 0) + 1
                hits.append(
                    {
                        **data,
                        "snippet": fts_meta.get(cid, {}).get("snippet") or data["text"][:260],
                        "score": round(rrf_score, 6),
                        "match_sources": match_sources,
                    }
                )
            elif cid == 0 and cid in fts_meta:
                iid = fts_meta[cid]["item_id"]
                item_data = zero_item_lookup.get(iid)
                if not item_data or per_item_counts.get(iid, 0) >= max_per_item:
                    continue
                per_item_counts[iid] = per_item_counts.get(iid, 0) + 1
                hits.append(
                    {
                        "chunk_id": 0,
                        "item_id": iid,
                        "locator": "Metadata",
                        "text": item_data.get("user_notes") or item_data["title"],
                        "start_time_sec": None,
                        "end_time_sec": None,
                        "title": item_data["title"],
                        "domain": item_data["domain"],
                        "content_type": item_data["content_type"],
                        "source_platform": item_data["source_platform"],
                        "primary_date": item_data["primary_date"],
                        "primary_date_type": item_data["primary_date_type"],
                        "canonical_path": item_data["canonical_path"],
                        "availability": item_data["availability"],
                        "snippet": fts_meta[cid]["snippet"],
                        "score": round(rrf_score, 6),
                        "match_sources": match_sources,
                    }
                )
            if len(hits) >= limit:
                break

        mode = "hybrid_rrf" if semantic_used else "lexical_fts5"
        return {
            "query": query,
            "mode": mode,
            "semantic_used": semantic_used,
            "total_returned": len(hits),
            "hits": hits,
        }
