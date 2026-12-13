"""Long-term memory (FR-19, S3-MU-2): the user's most similar previous reports.

- ``remember(report_id)``: after a report is stored, embed "question + summary" into
  ``reports.embedding`` (HNSW index, migration 0003).
- ``recall(...)``: before a job runs, the K nearest previous reports of the same user
  (completed, not deleted, memory switched on) become ``ctx.settings["related_reports"]``,
  which the Planner (S3-OG-3) already reads.

Memory is an extra, never a requirement: an embedding failure (Ollama down) logs and
returns nothing instead of failing the job.
"""

from __future__ import annotations

import json
import math
import uuid
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select, text

from app.agents.planner.agent import MEMORY_KEY
from app.models import Report, ResearchJob

if TYPE_CHECKING:
    from app.db.session import Database
    from app.rag.embeddings import EmbeddingProvider

logger = structlog.get_logger(__name__)

MAX_EMBED_CHARS = 4000

_RECALL = text(
    """
    SELECT j.question AS question, COALESCE(r.summary, r.title) AS summary,
           r.embedding <=> CAST(:embedding AS vector) AS distance
    FROM reports AS r
    JOIN research_jobs AS j ON j.id = r.job_id
    JOIN users AS u ON u.id = j.user_id
    WHERE j.user_id = :user_id
      AND u.memory_on
      AND j.deleted_at IS NULL
      AND j.status = 'completed'
      AND j.id <> :exclude_job_id
      AND r.embedding IS NOT NULL
    ORDER BY r.embedding <=> CAST(:embedding AS vector)
    LIMIT :k
    """
)


def _memory_text(question: str, summary: str | None) -> str:
    return f"{question}\n\n{summary or ''}".strip()[:MAX_EMBED_CHARS]


class LongTermMemory:
    def __init__(
        self,
        db: Database,
        embeddings: EmbeddingProvider,
        *,
        top_k: int = 3,
        max_distance: float = 0.5,
    ) -> None:
        self._db = db
        self._embeddings = embeddings
        self.top_k = top_k
        self.max_distance = max_distance

    async def _embed(self, value: str) -> list[float] | None:
        try:
            [vector] = await self._embeddings.embed([value])
        except Exception as exc:
            logger.info("memory_embedding_unavailable", error=type(exc).__name__)
            return None
        if (
            len(vector) != self._embeddings.dimensions
            or not any(vector)
            or not all(math.isfinite(x) for x in vector)
        ):
            logger.warning("memory_embedding_invalid")
            return None
        return vector

    async def remember(self, report_id: uuid.UUID) -> bool:
        """Store the report's embedding. True when it was written."""
        async with self._db.session() as session:
            row = (
                await session.execute(
                    select(ResearchJob.question, Report.summary)
                    .join(Report, Report.job_id == ResearchJob.id)
                    .where(Report.id == report_id)
                )
            ).one_or_none()
        if row is None:
            return False
        vector = await self._embed(_memory_text(row.question, row.summary))
        if vector is None:
            return False
        async with self._db.session() as session:
            report = await session.get(Report, report_id)
            if report is None:
                return False
            report.embedding = vector
        return True

    async def recall(
        self, *, user_id: str, question: str, exclude_job_id: str | None = None
    ) -> list[dict[str, Any]]:
        """[{"question", "summary"}] of the most similar previous reports, nearest first."""
        vector = await self._embed(question)
        if vector is None:
            return []
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    _RECALL,
                    {
                        "embedding": json.dumps(vector),
                        "user_id": uuid.UUID(user_id),
                        "exclude_job_id": uuid.UUID(exclude_job_id)
                        if exclude_job_id
                        else uuid.UUID(int=0),
                        "k": self.top_k,
                    },
                )
            ).mappings()
            return [
                {"question": r["question"], "summary": r["summary"] or ""}
                for r in rows
                if r["distance"] is not None and float(r["distance"]) <= self.max_distance
            ]

    async def settings_for(self, *, user_id: str, question: str, job_id: str) -> dict[str, Any]:
        """``AgentContext.settings`` entries for this job (empty when nothing is related)."""
        related = await self.recall(user_id=user_id, question=question, exclude_job_id=job_id)
        return {MEMORY_KEY: related} if related else {}
