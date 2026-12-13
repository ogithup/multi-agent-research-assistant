"""S3-MU-2 on real Postgres + pgvector: long-term memory and PDF upload indexing.

Embeddings are deterministic test vectors (no Ollama); storage is in memory (no MinIO).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy import func, select

from app.core.errors import NotFoundError
from app.db.base import EMBEDDING_DIM
from app.memory import LongTermMemory
from app.models import Chunk, JobStatus, Report, ResearchJob, User
from app.rag.ingest import PdfIndexKey
from app.services.storage import InMemoryStorage
from app.services.upload_service import PgPdfIndexStore, create_upload, index_upload

TOPICS = ("face", "quic", "rag")


def _vec(text: str) -> list[float]:
    """One axis per topic word: texts about the same topic are close."""
    v = [0.0] * EMBEDDING_DIM
    low = text.lower()
    for i, word in enumerate(TOPICS):
        if word in low:
            v[i] = 1.0
    v[EMBEDDING_DIM - 1] = 0.05  # never the zero vector
    return v


class TopicEmbeddings:
    dimensions = EMBEDDING_DIM

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        if self.fail:
            raise RuntimeError("ollama down")
        return [_vec(t) for t in texts]


async def _report(db: Any, user: User, question: str, *, status: str = "completed") -> uuid.UUID:
    async with db.session() as s:
        job = ResearchJob(user_id=user.id, question=question, params={}, status=status)
        report = Report(job=job, title=question, markdown="x", summary=f"Summary: {question}")
        s.add_all([job, report])
        await s.flush()
        return report.id


async def _user(db: Any, memory_on: bool = True) -> User:
    async with db.session() as s:
        user = User(email=f"mem-{uuid.uuid4().hex[:8]}@mara.local", memory_on=memory_on)
        s.add(user)
    return user


async def test_recall_returns_the_users_similar_reports(pg_database: Any) -> None:
    emb = TopicEmbeddings()
    memory = LongTermMemory(pg_database, emb, top_k=2, max_distance=0.5)
    me, other = await _user(pg_database), await _user(pg_database)

    face = await _report(pg_database, me, "Mobile face recognition: EdgeFace vs GhostFaceNet")
    quic = await _report(pg_database, me, "QUIC vs TCP handshake latency")
    leak = await _report(pg_database, other, "Another user's face recognition study")
    failed = await _report(pg_database, me, "Failed face job", status=JobStatus.FAILED.value)
    for rid in (face, quic, leak, failed):
        assert await memory.remember(rid)

    async with pg_database.session() as s:
        stored = await s.get(Report, face)
        assert stored is not None and stored.embedding is not None

    related = await memory.recall(
        user_id=str(me.id), question="Which face model is best on phones?"
    )
    assert related == [
        {
            "question": "Mobile face recognition: EdgeFace vs GhostFaceNet",
            "summary": "Summary: Mobile face recognition: EdgeFace vs GhostFaceNet",
        }
    ]  # not QUIC (too far), not the other user's, not the failed job

    # The job being planned is never its own memory.
    async with pg_database.session() as s:
        face_job = await s.scalar(select(Report.job_id).where(Report.id == face))
    assert (
        await memory.recall(
            user_id=str(me.id), question="face models", exclude_job_id=str(face_job)
        )
        == []
    )


async def test_memory_off_or_embeddings_down_means_no_memory(pg_database: Any) -> None:
    off = await _user(pg_database, memory_on=False)
    rid = await _report(pg_database, off, "face recognition")
    assert await LongTermMemory(pg_database, TopicEmbeddings()).remember(rid)
    assert (
        await LongTermMemory(pg_database, TopicEmbeddings()).recall(
            user_id=str(off.id), question="face"
        )
        == []
    )

    down = LongTermMemory(pg_database, TopicEmbeddings(fail=True))
    assert await down.remember(rid) is False
    assert (
        await down.settings_for(user_id=str(off.id), question="face", job_id=str(uuid.uuid4()))
        == {}
    )


def _pdf(pages: list[str]) -> bytes:
    import fitz

    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 550, 800), text, fontsize=11)
    data: bytes = doc.tobytes()
    doc.close()
    return data


async def test_uploaded_pdf_is_indexed_once_for_its_owner(pg_database: Any) -> None:
    storage = InMemoryStorage()
    owner = await _user(pg_database)
    body = _pdf(["RAG chunking and overlap. " * 40, "Hybrid search with BM25 and vectors. " * 40])
    async with pg_database.session() as s:
        upload = await create_upload(
            s, storage, owner, filename="rag.pdf", content_type="application/pdf", body=body
        )
        upload_id, source_id = upload.id, upload.source_id

    emb = TopicEmbeddings()
    assert await index_upload(pg_database, storage, emb, upload_id, embedding_version="test")
    async with pg_database.session() as s:
        chunks = (
            (
                await s.execute(
                    select(Chunk).where(Chunk.source_id == source_id).order_by(Chunk.ordinal)
                )
            )
            .scalars()
            .all()
        )
    assert len(chunks) >= 2
    assert chunks[0].page == 1 and chunks[-1].page == 2
    assert all(c.embedding is not None and c.embedding_version == "test" for c in chunks)

    # Retry (arq) does not duplicate; a new embedding version may re-index.
    calls = emb.calls
    assert not await index_upload(pg_database, storage, emb, upload_id, embedding_version="test")
    assert emb.calls == calls  # skipped before embedding anything
    async with pg_database.session() as s:
        n = await s.scalar(
            select(func.count()).select_from(Chunk).where(Chunk.source_id == source_id)
        )
    assert n == len(chunks)


async def test_index_store_rejects_someone_elses_upload(pg_database: Any) -> None:
    storage = InMemoryStorage()
    owner, intruder = await _user(pg_database), await _user(pg_database)
    async with pg_database.session() as s:
        upload = await create_upload(
            s,
            storage,
            owner,
            filename="a.pdf",
            content_type="application/pdf",
            body=_pdf(["face recognition " * 50]),
        )
    key = PdfIndexKey(intruder.id, upload.id, upload.source_id, "0" * 64, "test")
    with pytest.raises(NotFoundError):
        await PgPdfIndexStore(pg_database).contains(key)
