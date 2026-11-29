from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.session import Database
from app.models import JobEvent, JobStatus, Report, ReportSource, ResearchJob, Source, User


async def test_job_with_events_report_and_sources_roundtrip(database: Database) -> None:
    async with database.session() as session:
        user = User(email="dev@mara.local")
        job = ResearchJob(
            user=user, question="EdgeFace vs GhostFaceNet?", params={"depth": "quick"}
        )
        job.events.append(JobEvent(type="agent_started", payload={"agent": "planner"}))
        job.events.append(JobEvent(type="completed", payload={}))
        source = Source(url="https://arxiv.org/abs/2307.01838", title="EdgeFace", type="arxiv")
        report = Report(job=job, title="EdgeFace vs GhostFaceNet", markdown="# Rapor [1]")
        report.sources.append(ReportSource(source=source, n=1))
        session.add_all([user, job, report])

    async with database.session() as session:
        stored = (await session.execute(select(ResearchJob))).scalar_one()
        assert stored.job_status is JobStatus.QUEUED
        assert stored.cost_usd == Decimal("0")
        assert stored.params == {"depth": "quick"}
        events = (await session.execute(select(JobEvent).order_by(JobEvent.id))).scalars().all()
        assert [e.type for e in events] == ["agent_started", "completed"]
        assert events[0].id < events[1].id  # monotonically increasing → Last-Event-ID
        stored_report = (await session.execute(select(Report))).scalar_one()
        await session.refresh(stored_report, ["sources"])
        assert [(rs.n, rs.source.title) for rs in stored_report.sources] == [(1, "EdgeFace")]


async def _add_all(database: Database, *objects: object) -> None:
    async with database.session() as session:
        session.add_all(objects)


async def test_user_email_is_unique(database: Database) -> None:
    with pytest.raises(IntegrityError):
        await _add_all(database, User(email="a@b.co"), User(email="a@b.co"))


async def test_invalid_status_rejected(database: Database) -> None:
    user = User(email="x@y.co")
    job = ResearchJob(user=user, question="q" * 20, params={}, status="bogus")
    with pytest.raises(IntegrityError):
        await _add_all(database, user, job)


def test_terminal_statuses() -> None:
    assert {s for s in JobStatus if s.is_terminal} == {
        JobStatus.COMPLETED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    }
