"""FR-14 on Postgres: follow-up passages come from the hybrid retriever over the report's
own indexed sources, labelled with the report's [n]."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from app.db.base import EMBEDDING_DIM
from app.models import Chunk, Report, ReportSource, ResearchJob, Source, User
from app.rag.retriever import HybridRetriever
from app.services import followup_service
from app.services.followup_service import Passage


class Embeddings:
    dimensions = EMBEDDING_DIM

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * (EMBEDDING_DIM - 1) for _ in texts]


class Recording:
    passages: list[Passage]

    async def answer(
        self, *, report_question: str, question: str, passages: list[Passage]
    ) -> tuple[str, float]:
        self.passages = passages
        return f"{passages[0].text} [{passages[0].n}]", 0.0


async def test_ask_uses_retrieved_chunks_with_report_numbers(pg_database: Any) -> None:
    tag = uuid.uuid4().hex[:8]
    async with pg_database.session() as s:
        user = User(email=f"ask-{tag}@mara.local")
        job = ResearchJob(user=user, question="EdgeFace?", params={}, status="completed")
        other = Source(url=f"https://example.org/{tag}", title="Other", type="web")
        edge = Source(url=f"https://arxiv.org/abs/{tag}", title="EdgeFace", type="arxiv")
        report = Report(job=job, title="t", markdown="Rapor [2]\n\n## Kaynakça\n[1] a\n[2] b")
        report.sources = [ReportSource(source=other, n=1), ReportSource(source=edge, n=2)]
        chunk = Chunk(
            source=edge,
            ordinal=0,
            page=3,
            text="EdgeFace reaches 99.73 on LFW benchmark",
            start_char=0,
            end_char=39,
            token_count=8,
            content_hash="d" * 64,
            embedding_version="test",
            embedding=[1.0] + [0.0] * (EMBEDDING_DIM - 1),
        )
        s.add_all([user, job, other, edge, report, chunk])
        await s.flush()
        report_id = report.id

    answerer = Recording()
    async with pg_database.session() as s:
        user_row = await s.get(User, user.id)
        assert user_row is not None
        resp = await followup_service.ask(
            s,
            user_row,
            report_id,
            "EdgeFace LFW benchmark",
            answerer=answerer,
            retriever=HybridRetriever(pg_database, Embeddings(), user_id=str(user.id)),
        )
    assert answerer.passages[0] == Passage(2, "EdgeFace reaches 99.73 on LFW benchmark", "page 3")
    assert [src.n for src in resp.sources] == [2] and resp.sources[0].title == "EdgeFace"
