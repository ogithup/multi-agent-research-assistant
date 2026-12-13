"""S3-MU-1: chunks, uploads, evidence, citations, reports.embedding (SQLite)."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.base import EMBEDDING_DIM
from app.db.session import Database
from app.models import (
    Chunk,
    Citation,
    Evidence,
    Report,
    ReportSource,
    ResearchJob,
    Source,
    Upload,
    User,
)

VEC = [0.5] * EMBEDDING_DIM


def _chunk(source: Source, ordinal: int = 0, **kw: object) -> Chunk:
    values: dict[str, object] = {
        "source": source,
        "ordinal": ordinal,
        "page": 1,
        "text": "EdgeFace reaches 99.73% on LFW.",
        "start_char": 0,
        "end_char": 31,
        "token_count": 9,
        "content_hash": "a" * 64,
        "embedding_version": "bge-m3@ollama",
        "embedding": VEC,
        **kw,
    }
    return Chunk(**values)


async def test_report_with_evidence_citations_and_embedding_roundtrip(database: Database) -> None:
    async with database.session() as session:
        user = User(email="mu1@mara.local")
        job = ResearchJob(user=user, question="EdgeFace vs GhostFaceNet?", params={})
        source = Source(url="https://arxiv.org/abs/2307.01838", title="EdgeFace", type="arxiv")
        chunk = _chunk(source)
        ev = Evidence(
            job=job,
            key="e1",
            source=source,
            chunk=chunk,
            sub_question_id="sq1",
            quote="EdgeFace reaches 99.73% on LFW.",
            location="page 1",
            claim="EdgeFace LFW 99.73%",
            score=0.9,
        )
        report = Report(job=job, title="t", markdown="EdgeFace [1]", embedding=VEC)
        report.sources.append(ReportSource(source=source, n=1))
        report.citations.append(Citation(n=1, evidence=ev))
        session.add_all([user, job, source, chunk, ev, report])

    async with database.session() as session:
        stored = (await session.execute(select(Report))).scalar_one()
        await session.refresh(stored, ["citations"])
        assert stored.embedding is not None and len(stored.embedding) == EMBEDDING_DIM
        [cit] = stored.citations
        await session.refresh(cit, ["evidence"])
        assert (cit.n, cit.evidence.key, cit.evidence.quote) == (
            1,
            "e1",
            "EdgeFace reaches 99.73% on LFW.",
        )
        stored_chunk = (await session.execute(select(Chunk))).scalar_one()
        assert stored_chunk.embedding == VEC
        assert stored_chunk.page == 1 and stored_chunk.end_char == 31


async def test_same_chunk_version_cannot_be_indexed_twice(database: Database) -> None:
    source = Source(url="https://example.org/a", type="web")
    with pytest.raises(IntegrityError):
        async with database.session() as session:
            session.add_all([source, _chunk(source, 0), _chunk(source, 0)])


async def test_new_embedding_version_may_reindex_same_content(database: Database) -> None:
    source = Source(url="https://example.org/b", type="web")
    async with database.session() as session:
        session.add_all(
            [source, _chunk(source, 0), _chunk(source, 0, embedding_version="bge-m3@v2")]
        )
    async with database.session() as session:
        assert len((await session.execute(select(Chunk))).scalars().all()) == 2


@pytest.mark.parametrize(
    "bad",
    [{"ordinal": -1}, {"page": 0}, {"start_char": 5, "end_char": 5}],
    ids=["negative-ordinal", "zero-page", "empty-span"],
)
async def test_chunk_checks(database: Database, bad: dict[str, int]) -> None:
    source = Source(url="https://example.org/c", type="web")
    with pytest.raises(IntegrityError):
        async with database.session() as session:
            session.add_all([source, _chunk(source, **bad)])


async def test_upload_owns_exactly_one_source(database: Database) -> None:
    user = User(email="pdf@mara.local")
    source = Source(url="upload://u1", type="upload")

    def upload(key: str) -> Upload:
        return Upload(
            user=user,
            source=source,
            filename="paper.pdf",
            content_type="application/pdf",
            size_bytes=1234,
            sha256="b" * 64,
            object_key=key,
        )

    async with database.session() as session:
        session.add_all([user, source, upload("uploads/u1.pdf")])
    with pytest.raises(IntegrityError):
        async with database.session() as session:
            session.add(upload("uploads/u2.pdf"))


async def test_evidence_key_is_unique_per_job(database: Database) -> None:
    user = User(email="ev@mara.local")
    job = ResearchJob(user=user, question="q" * 20, params={})
    source = Source(url="https://example.org/d", type="web")

    def ev() -> Evidence:
        return Evidence(job=job, key="e1", source=source, sub_question_id="sq1", quote="x")

    with pytest.raises(IntegrityError):
        async with database.session() as session:
            session.add_all([user, job, source, ev(), ev()])
