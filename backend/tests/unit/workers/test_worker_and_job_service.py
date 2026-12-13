"""Unit tests for ARQ worker and job_service lifecycle transitions (S2-MU-1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from app.agents.base import EmitFn
from app.core.config import Settings
from app.db.session import Database
from app.models import JobEvent, JobStatus, ResearchJob
from app.orchestrator.contracts import ResearchPlan, SubQuestion
from app.orchestrator.graph import JobCancelledError
from app.orchestrator.state import initial_state
from app.schemas.research import ResearchCreate
from app.services import job_service, research_service
from app.services.fake_runner import run_research as fake_run_research
from app.services.runner import ResearchJobInput, RunnerResult
from app.services.users import get_or_create_user
from app.workers.worker import WorkerSettings, run_research_job, shutdown, startup


class _FakeArqPool:
    def __init__(self) -> None:
        self.enqueued: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> str:
        self.enqueued.append((function, args, kwargs))
        return str(kwargs.get("_job_id", "fake-arq-id"))


class _FakeCancelSignal:
    def __init__(self, *, cancelled: bool = False) -> None:
        self.cancelled = cancelled

    async def is_cancelled(self, job_id: str) -> bool:
        return self.cancelled


async def _seed_job(database: Database) -> ResearchJob:
    async with database.session() as session:
        user = await get_or_create_user(session, "dev@mara.local")
        return await research_service.create_job(
            session,
            user,
            ResearchCreate(question="Compare EdgeFace and GhostFaceNet on mobile devices."),
        )


async def test_api_enqueues_job_to_arq_pool(app: FastAPI, client: httpx.AsyncClient) -> None:
    pool = _FakeArqPool()
    app.state.arq_pool = pool

    response = await client.post(
        "/api/v1/research",
        json={"question": "Compare EdgeFace and GhostFaceNet on mobile devices."},
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    assert len(pool.enqueued) == 1
    fn_name, args, kwargs = pool.enqueued[0]
    assert fn_name == "run_research_job"
    assert args == (job_id,)
    assert kwargs["_job_id"] == f"research:{job_id}"

    # Because ARQ pool took ownership, job stays queued until worker runs it.
    status_resp = await client.get(f"/api/v1/research/{job_id}")
    assert status_resp.json()["status"] == "queued"


async def test_worker_executes_job_to_completed(database: Database, settings: Settings) -> None:
    job = await _seed_job(database)
    ctx: dict[str, Any] = {
        "settings": settings,
        "db": database,
        "runner": fake_run_research,
        "cancel_signal": _FakeCancelSignal(cancelled=False),
    }
    await startup(ctx)
    try:
        result_status = await run_research_job(ctx, str(job.id))
        assert result_status == "completed"
    finally:
        await shutdown(ctx)

    async with database.session() as session:
        refreshed = await session.get(ResearchJob, job.id)
        assert refreshed is not None
        assert refreshed.status == JobStatus.COMPLETED.value
        assert refreshed.started_at is not None
        assert refreshed.finished_at is not None


async def test_job_cancelled_error_persists_cancelled_and_partial_cost(
    database: Database,
) -> None:
    job = await _seed_job(database)

    async def cancelled_runner(job_in: ResearchJobInput, emit: EmitFn) -> RunnerResult:
        state = initial_state(
            job_id=job_in.job_id,
            user_id=job_in.user_id,
            question=job_in.question,
            params=job_in.params,
        )
        state["cost"].total_usd = 0.042
        state["plan"] = ResearchPlan(
            sub_questions=[
                SubQuestion(id="q1", text="Compare LFW accuracy", queries=["EdgeFace LFW"])
            ],
            rationale="test plan",
        )
        raise JobCancelledError(state)

    final = await job_service.execute_research_job(
        database, job.id, cancelled_runner, timeout_s=10.0
    )
    assert final is JobStatus.CANCELLED

    async with database.session() as session:
        refreshed = await session.get(ResearchJob, job.id)
        assert refreshed is not None
        assert refreshed.status == JobStatus.CANCELLED.value
        assert refreshed.finished_at is not None
        assert refreshed.cost_usd == Decimal("0.0420")
        assert refreshed.plan is not None
        assert refreshed.plan["rationale"] == "test plan"

        events = list(
            await session.scalars(
                select(JobEvent.type).where(JobEvent.job_id == job.id).order_by(JobEvent.id)
            )
        )
        assert events[-1] == "cancelled"


async def test_pre_cancelled_job_skips_runner(database: Database) -> None:
    job = await _seed_job(database)
    called = False

    async def should_not_run(job_in: ResearchJobInput, emit: EmitFn) -> RunnerResult:
        nonlocal called
        called = True
        raise AssertionError("runner should not execute")

    final = await job_service.execute_research_job(
        database,
        job.id,
        should_not_run,
        timeout_s=10.0,
        cancel_signal=_FakeCancelSignal(cancelled=True),
    )
    assert final is JobStatus.CANCELLED
    assert called is False


async def test_resume_running_job_on_worker_retry(database: Database) -> None:
    job = await _seed_job(database)
    async with database.session() as session:
        row = await session.get(ResearchJob, job.id)
        assert row is not None
        row.status = JobStatus.RUNNING.value

    # Without allow_resume, a running job is skipped to prevent duplicate execution.
    skipped = await job_service.execute_research_job(
        database, job.id, fake_run_research, timeout_s=10.0, allow_resume=False
    )
    assert skipped is JobStatus.RUNNING

    # With allow_resume=True (ARQ retry after crash), it resumes and completes.
    resumed = await job_service.execute_research_job(
        database, job.id, fake_run_research, timeout_s=10.0, allow_resume=True
    )
    assert resumed is JobStatus.COMPLETED


def test_worker_settings_contract() -> None:
    assert run_research_job in WorkerSettings.functions
    assert WorkerSettings.max_jobs >= 1
    assert WorkerSettings.max_tries >= 2


async def test_worker_restart_builds_fresh_resources(settings: Settings) -> None:
    """``arq --watch`` calls shutdown then startup with the same ctx."""
    ctx: dict[str, Any] = {"settings": settings}
    await startup(ctx)
    first = ctx["db"]
    await shutdown(ctx)
    assert "db" not in ctx and ctx["settings"] is settings

    await startup(ctx)
    assert ctx["db"] is not first
    await shutdown(ctx)
