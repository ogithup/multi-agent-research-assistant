"""``_upsert_sources`` must be atomic (issue #36 / S1-MU-3).

* SQLite tests (always run) check the merge semantics of the shared ``sources`` table.
* The PostgreSQL test reproduces the original bug: 8 concurrent jobs that find the same
  URLs. It only runs when ``TEST_POSTGRES_URL`` points at a database, e.g. the compose one:

    TEST_POSTGRES_URL=postgresql+asyncpg://mara:mara@localhost:5433/mara \
        uv run pytest tests/unit/services/test_source_upsert.py
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import func, select, text

from app.agents.base import EmitFn
from app.db.base import Base
from app.db.session import Database
from app.models import JobStatus, ResearchJob, Source, User
from app.orchestrator.contracts import SourceType
from app.services import job_service
from app.services.runner import ResearchJobInput, RunnerResult, RunnerSource

URLS = [f"https://example.org/paper-{i}" for i in range(6)]


def _result(urls: list[str], *, title_prefix: str = "Paper") -> RunnerResult:
    return RunnerResult(
        markdown="# Report " + " ".join(f"[{i}]" for i in range(1, len(urls) + 1)),
        sources=[
            RunnerSource(n=i, url=url, title=f"{title_prefix} {i}", type=SourceType.WEB)
            for i, url in enumerate(urls, start=1)
        ],
    )


async def test_upsert_inserts_new_sources_in_citation_order(database: Database) -> None:
    async with database.session() as session:
        linked = await job_service._upsert_sources(session, _result(URLS))
    assert [n for n, _ in linked] == [1, 2, 3, 4, 5, 6]
    assert [source.url for _, source in linked] == URLS
    async with database.session() as session:
        assert await session.scalar(select(func.count()).select_from(Source)) == len(URLS)


async def test_upsert_reuses_existing_row_and_keeps_known_values(database: Database) -> None:
    async with database.session() as session:
        session.add(Source(url=URLS[0], type="arxiv", title="Original", doi="10.1/orig"))
    async with database.session() as session:
        before = await session.scalar(select(Source).where(Source.url == URLS[0]))
        assert before is not None
        original_id = before.id

    incoming = RunnerResult(
        markdown="x [1]",
        sources=[RunnerSource(n=1, url=URLS[0], title="", doi=None, type=SourceType.WEB)],
    )
    async with database.session() as session:
        linked = await job_service._upsert_sources(session, incoming)
    assert linked[0][1].id == original_id

    async with database.session() as session:
        row = await session.scalar(select(Source).where(Source.url == URLS[0]))
        assert row is not None
        # Empty incoming title/doi must not wipe what we already know; type stays.
        assert (row.title, row.doi, row.type) == ("Original", "10.1/orig", "arxiv")
        assert row.fetched_at is not None


async def test_upsert_fills_missing_title_and_doi(database: Database) -> None:
    async with database.session() as session:
        session.add(Source(url=URLS[0], type="web"))
    incoming = RunnerResult(
        markdown="x [1]",
        sources=[RunnerSource(n=1, url=URLS[0], title="New title", doi="10.1/new")],
    )
    async with database.session() as session:
        linked = await job_service._upsert_sources(session, incoming)
    assert (linked[0][1].title, linked[0][1].doi) == ("New title", "10.1/new")


async def test_upsert_deduplicates_urls_within_one_result(database: Database) -> None:
    incoming = RunnerResult(
        markdown="x [1] [2]",
        sources=[
            RunnerSource(n=1, url=URLS[0], title="A"),
            RunnerSource(n=2, url=URLS[0], title="A again"),
        ],
    )
    async with database.session() as session:
        linked = await job_service._upsert_sources(session, incoming)
    assert [n for n, _ in linked] == [1]


async def test_upsert_with_no_sources_is_a_noop(database: Database) -> None:
    async with database.session() as session:
        assert await job_service._upsert_sources(session, RunnerResult(markdown="x")) == []


# --------------------------------------------------------------------------- PostgreSQL

POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL")


@pytest.fixture
async def postgres_db() -> AsyncIterator[Database]:
    """Isolated schema in a real PostgreSQL so the test never touches dev data."""
    if not POSTGRES_URL:
        pytest.skip("TEST_POSTGRES_URL is not set")
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = Database(POSTGRES_URL)
    async with admin.engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    db = Database(
        POSTGRES_URL,
        pool_size=12,
        connect_args={"server_settings": {"search_path": schema}},
    )
    try:
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield db
    finally:
        await db.dispose()
        async with admin.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


async def test_eight_concurrent_jobs_with_same_sources_all_complete(postgres_db: Database) -> None:
    async with postgres_db.session() as session:
        user = User(email="dev@example.test")
        session.add(user)
        await session.flush()
        jobs = [ResearchJob(user_id=user.id, question=f"q{i}") for i in range(8)]
        session.add_all(jobs)
        await session.flush()
        job_ids = [job.id for job in jobs]

    async def runner(job: ResearchJobInput, emit: EmitFn) -> RunnerResult:
        # Every job "finds" the same sources; give half of them a different order to
        # also cover the lock-ordering (deadlock) case.
        urls = URLS if int(job.question[1:]) % 2 == 0 else list(reversed(URLS))
        await asyncio.sleep(0.05)  # make sure all jobs reach the DB write together
        return _result(urls)

    await asyncio.gather(
        *(
            job_service.execute_research_job(postgres_db, job_id, runner, timeout_s=30)
            for job_id in job_ids
        )
    )

    async with postgres_db.session() as session:
        statuses = list(await session.scalars(select(ResearchJob.status)))
        source_count = await session.scalar(select(func.count()).select_from(Source))
    assert statuses == [JobStatus.COMPLETED.value] * 8
    assert source_count == len(URLS)
