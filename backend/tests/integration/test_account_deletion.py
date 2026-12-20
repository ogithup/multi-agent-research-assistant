"""KVKK erasure on real Postgres (S4-MU-3, NFR-13).

A real job runs through the worker path (graph v1 + Postgres checkpointer), then
DELETE /me's service removes the user. Checks what SQLite unit tests can not:
the FK graph (CASCADE / RESTRICT), the LangGraph checkpoint tables and that shared
web sources survive while the user's uploaded source goes.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import func, select, text

from app import telemetry
from app.llm import LLMGateway
from app.models import (
    Chunk,
    JobStatus,
    Report,
    ReportSource,
    ResearchJob,
    Source,
    Upload,
    User,
)
from app.orchestrator.contracts import SourceType
from app.schemas.research import ResearchCreate
from app.services import account_service, research_service
from app.services.job_service import execute_research_job
from app.services.runner import graph_runner
from app.services.storage import InMemoryStorage
from app.services.users import get_or_create_user
from tests.integration.fixture_tools import fixture_registry, load_scenario

pytestmark = pytest.mark.cassette("worker_e2e")

EMAIL = "kvkk@mara.local"


async def _run_job(db: Any, cassette: Any, checkpointer: Any) -> uuid.UUID:
    async with db.session() as session:
        user = await get_or_create_user(session, EMAIL)
        body = ResearchCreate(
            question=load_scenario()["query"], source_types=[SourceType.WEB], lang="tr"
        )
        job_id = (await research_service.create_job(session, user, body)).id
    runner = graph_runner(
        llm_factory=lambda job: telemetry.instrument_gateway(
            LLMGateway(cassette, budget_usd=job.params.max_budget_usd)
        ),
        tools=fixture_registry().registry,
        checkpointer=checkpointer,
    )
    assert await execute_research_job(db, job_id, runner, timeout_s=120) is JobStatus.COMPLETED
    return job_id


async def _checkpoint_rows(db: Any, job_id: uuid.UUID) -> int:
    async with db.session() as s:
        return int(
            await s.scalar(
                text("SELECT count(*) FROM checkpoints WHERE thread_id = :t"), {"t": str(job_id)}
            )
            or 0
        )


async def test_delete_account_on_postgres(
    cassette: Any, pg_database: Any, checkpointer: Any
) -> None:
    job_id = await _run_job(pg_database, cassette, checkpointer)
    assert await _checkpoint_rows(pg_database, job_id) > 0

    async with pg_database.session() as s:
        user = await s.scalar(select(User).where(User.email == EMAIL))
        assert user is not None
        report = await s.scalar(select(Report).where(Report.job_id == job_id))
        assert report is not None
        web_source_ids = list(
            await s.scalars(
                select(ReportSource.source_id).where(ReportSource.report_id == report.id)
            )
        )
        # A private upload with an indexed chunk.
        upload_source = Source(type="upload", url=f"upload://{uuid.uuid4()}", title="özel.pdf")
        s.add(upload_source)
        await s.flush()
        upload = Upload(
            user_id=user.id,
            source_id=upload_source.id,
            filename="özel.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256="0" * 64,
            object_key=f"uploads/{user.id}/x.pdf",
        )
        s.add(upload)
        s.add(
            Chunk(
                source_id=upload_source.id,
                ordinal=0,
                text="gizli içerik",
                start_char=0,
                end_char=12,
                token_count=2,
                content_hash="1" * 64,
                embedding_version="bge-m3",
            )
        )
        await s.commit()
        user_id, upload_source_id, report_id = user.id, upload_source.id, report.id
        upload_id = upload.id

    uploads, exports = InMemoryStorage(), InMemoryStorage()
    await uploads.put(f"uploads/{user_id}/x.pdf", b"%PDF-", "application/pdf")
    await exports.put(f"{user_id}/{report_id}/v1.pdf", b"%PDF-", "application/pdf")

    async with pg_database.session() as s:
        user = await s.get(User, user_id)
        plan = await account_service.delete_account(s, user)
        await s.commit()
    await account_service.purge_objects(plan, uploads, exports)

    async with pg_database.session() as s:
        assert await s.get(User, user_id) is None
        assert (
            await s.scalar(
                select(func.count()).select_from(ResearchJob).where(ResearchJob.user_id == user_id)
            )
            == 0
        )
        assert await s.get(Report, report_id) is None
        assert await s.get(Upload, upload_id) is None
        assert await s.get(Source, upload_source_id) is None
        assert (
            await s.scalar(
                select(func.count()).select_from(Chunk).where(Chunk.source_id == upload_source_id)
            )
            == 0
        )
        # Shared web sources are not personal data and stay for other users.
        for source_id in web_source_ids:
            assert await s.get(Source, source_id) is not None
        for table in ("checkpoints", "checkpoint_writes", "checkpoint_blobs"):
            left = await s.scalar(
                text(f"SELECT count(*) FROM {table} WHERE thread_id = :t"),  # noqa: S608
                {"t": str(job_id)},
            )
            assert left == 0, table
    assert uploads.objects == {} and exports.objects == {}
