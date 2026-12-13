"""S3-MU-1 ↔ S3-RU-2: migration 0003's tables and indexes serve the hybrid retriever.

Real Postgres + pgvector, Alembic-migrated. No LLM; embeddings are fixed test vectors.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import text

from app.db.base import EMBEDDING_DIM
from app.models import Chunk, Report, ReportSource, ResearchJob, Source, User
from app.rag.retriever import HybridRetriever


def _vec(hot: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[hot] = 1.0
    return v


class FixedEmbeddings:
    dimensions = EMBEDDING_DIM

    def __init__(self, hot: int) -> None:
        self.hot = hot

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [_vec(self.hot) for _ in texts]


async def _seed(db: Any) -> tuple[User, ResearchJob, User]:
    tag = uuid.uuid4().hex[:8]
    async with db.session() as s:
        owner = User(email=f"owner-{tag}@mara.local")
        other = User(email=f"other-{tag}@mara.local")
        job = ResearchJob(user=owner, question="EdgeFace vs GhostFaceNet?", params={})
        cited = Source(url=f"https://arxiv.org/abs/{tag}", title="EdgeFace", type="arxiv")
        uncited = Source(url=f"https://example.org/{tag}", title="Other", type="web")
        report = Report(job=job, title="t", markdown="EdgeFace [1]")
        report.sources.append(ReportSource(source=cited, n=1))
        common = {"token_count": 10, "content_hash": "c" * 64, "embedding_version": "test"}
        s.add_all(
            [
                owner,
                other,
                job,
                cited,
                uncited,
                report,
                Chunk(
                    source=cited,
                    ordinal=0,
                    page=1,
                    text="EdgeFace LFW accuracy 99.73",
                    start_char=0,
                    end_char=27,
                    embedding=_vec(0),
                    **common,
                ),
                Chunk(
                    source=cited,
                    ordinal=1,
                    page=2,
                    text="GhostFaceNet parameters and FLOPs",
                    start_char=0,
                    end_char=33,
                    embedding=_vec(1),
                    **common,
                ),
                # Not in the report: must never be returned.
                Chunk(
                    source=uncited,
                    ordinal=0,
                    page=None,
                    text="EdgeFace LFW accuracy leak",
                    start_char=0,
                    end_char=26,
                    embedding=_vec(0),
                    **common,
                ),
            ]
        )
    return owner, job, other


async def test_retriever_runs_on_migrated_schema(pg_database: Any) -> None:
    owner, job, other = await _seed(pg_database)

    hits = await HybridRetriever(pg_database, FixedEmbeddings(0), user_id=str(owner.id)).search(
        "EdgeFace LFW", job_id=str(job.id), k=5
    )
    assert hits[0].text == "EdgeFace LFW accuracy 99.73"
    assert all("leak" not in h.text for h in hits)  # only the report's sources
    assert hits[0].page == 1

    # Another user cannot read this job's chunks.
    assert (
        await HybridRetriever(pg_database, FixedEmbeddings(0), user_id=str(other.id)).search(
            "EdgeFace", job_id=str(job.id)
        )
        == []
    )


async def test_hybrid_search_indexes_are_usable(pg_database: Any) -> None:
    async with pg_database.session() as s:
        await s.execute(text("SET LOCAL enable_seqscan = off"))
        fts = (
            (
                await s.execute(
                    text(
                        "EXPLAIN SELECT id FROM chunks WHERE to_tsvector('simple', text) "
                        "@@ websearch_to_tsquery('simple', 'edgeface')"
                    )
                )
            )
            .scalars()
            .all()
        )
        knn = (
            (
                await s.execute(
                    text(
                        "EXPLAIN SELECT id FROM chunks ORDER BY embedding <=> "
                        "CAST(:v AS vector) LIMIT 5"
                    ),
                    {"v": str(_vec(0))},
                )
            )
            .scalars()
            .all()
        )
        mem = (
            (
                await s.execute(
                    text(
                        "EXPLAIN SELECT id FROM reports ORDER BY embedding <=> "
                        "CAST(:v AS vector) LIMIT 3"
                    ),
                    {"v": str(_vec(0))},
                )
            )
            .scalars()
            .all()
        )
    assert any("ix_chunks_text_fts" in line for line in fts), fts
    assert any("ix_chunks_embedding_hnsw" in line for line in knn), knn
    assert any("ix_reports_embedding_hnsw" in line for line in mem), mem
