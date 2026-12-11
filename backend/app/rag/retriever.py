"""Rank a job's accessible chunks with PostgreSQL full text and pgvector."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import text

if TYPE_CHECKING:
    from app.db.session import Database
    from app.rag.embeddings import EmbeddingProvider

_LOGGER = logging.getLogger(__name__)
_RRF_OFFSET = 60
_MAX_RESULTS = 50
_SEARCH = text(
    """
    WITH accessible_sources AS (
        SELECT s.id, s.url
        FROM sources AS s
        JOIN research_jobs AS j ON j.id = :job_id
        WHERE j.user_id = :user_id
          AND j.deleted_at IS NULL
          AND s.type IN ('web', 'arxiv', 'semantic_scholar')
          AND CASE WHEN :use_source_urls THEN s.url = ANY(CAST(:source_urls AS text[])) ELSE EXISTS (
              SELECT 1 FROM reports AS r
              JOIN report_sources AS rs ON rs.report_id = r.id
              WHERE r.job_id = j.id AND rs.source_id = s.id
          ) END
    ),
    nearest AS (
        SELECT c.id, c.embedding <=> CAST(CAST(:embedding AS text) AS vector) AS distance
        FROM chunks AS c JOIN accessible_sources AS s ON s.id = c.source_id
        WHERE c.embedding IS NOT NULL AND CAST(:embedding AS text) IS NOT NULL
        ORDER BY distance
        LIMIT :candidate_limit
    ),
    matching AS (
        SELECT c.id, ts_rank_cd(
            to_tsvector('simple', c.text),
            websearch_to_tsquery('simple', :query)
        ) AS relevance
        FROM chunks AS c JOIN accessible_sources AS s ON s.id = c.source_id
        WHERE to_tsvector('simple', c.text) @@ websearch_to_tsquery('simple', :query)
        ORDER BY relevance DESC, c.id
        LIMIT :candidate_limit
    ),
    ranks AS (
        SELECT id, row_number() OVER (ORDER BY distance, id) AS rank FROM nearest
        UNION ALL
        SELECT id, row_number() OVER (ORDER BY relevance DESC, id) AS rank FROM matching
    ),
    fused AS (
        SELECT id, sum(1.0 / (:rank_offset + rank)) AS score FROM ranks GROUP BY id
    )
    SELECT c.id, c.source_id, s.url AS source_url, c.text, c.page, fused.score
    FROM fused
    JOIN chunks AS c ON fused.id = c.id
    JOIN accessible_sources AS s ON s.id = c.source_id
    ORDER BY fused.score DESC, c.id
    LIMIT :limit
    """
)


@dataclass(frozen=True)
class RetrievedChunk:
    id: str
    source_id: str
    source_url: str
    text: str
    page: int | None
    score: float


class HybridRetriever:
    """Per-user retriever. Callers supply their authenticated server-side user ID."""

    def __init__(self, db: Database, embeddings: EmbeddingProvider, *, user_id: str) -> None:
        self._db = db
        self._embeddings = embeddings
        self._user_id = UUID(user_id)

    async def search(self, query: str, *, job_id: str, k: int = 8) -> list[RetrievedChunk]:
        """Search the saved sources of an owned report."""
        return await self._search(query, job_id, k, source_urls=None)

    async def search_sources(
        self, query: str, *, job_id: str, source_urls: Sequence[str], k: int = 8
    ) -> list[RetrievedChunk]:
        """Search only public sources selected for the current sub-question."""
        return await self._search(query, job_id, k, source_urls=source_urls)

    async def _search(
        self, query: str, job_id: str, k: int, *, source_urls: Sequence[str] | None
    ) -> list[RetrievedChunk]:
        if type(k) is not int or not 1 <= k <= _MAX_RESULTS:
            raise ValueError(f"k must be an integer between 1 and {_MAX_RESULTS}")
        query = query.strip()
        if not query or (source_urls is not None and not source_urls):
            return []
        parsed_job_id = UUID(job_id)
        embedding = await self._embedding(query)
        async with self._db.session() as session:
            result = await session.execute(
                _SEARCH,
                {
                    "job_id": parsed_job_id,
                    "user_id": self._user_id,
                    "use_source_urls": source_urls is not None,
                    "source_urls": list(dict.fromkeys(source_urls or ())),
                    "query": query,
                    "embedding": embedding,
                    "candidate_limit": 4 * k,
                    "rank_offset": _RRF_OFFSET,
                    "limit": k,
                },
            )
            return [
                RetrievedChunk(
                    id=str(row["id"]),
                    source_id=str(row["source_id"]),
                    source_url=row["source_url"],
                    text=row["text"],
                    page=row["page"],
                    score=float(row["score"]),
                )
                for row in result.mappings()
            ]

    async def _embedding(self, query: str) -> str | None:
        try:
            vectors = await self._embeddings.embed([query])
        except Exception as exc:
            _LOGGER.info("Query embedding unavailable for retrieval (%s)", type(exc).__name__)
            return None
        if (
            len(vectors) != 1
            or len(vectors[0]) != self._embeddings.dimensions
            or not all(math.isfinite(component) for component in vectors[0])
        ):
            raise ValueError("Embedding provider returned an invalid query vector")
        # Cosine distance is undefined for the zero vector.
        return json.dumps(vectors[0], allow_nan=False) if any(vectors[0]) else None
