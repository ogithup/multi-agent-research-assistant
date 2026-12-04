"""Unit tests for POST /api/v1/research/{id}/cancel (S2-MU-3, FR-16)."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.agents.base import AgentContext
from app.db.session import Database
from app.llm import FakeLLM
from app.models import JobEvent, JobStatus, ResearchJob
from app.orchestrator import registry
from app.orchestrator.contracts import ResearchPlan, SubQuestion
from app.orchestrator.events import CANCEL_KEY, RedisCancelSignal
from app.orchestrator.graph import GraphConfig
from app.schemas.research import ResearchCreate
from app.services import job_service, research_service
from app.services.fake_runner import run_research as fake_run_research
from app.services.runner import graph_runner
from app.services.users import get_or_create_user


class _FakeRedis:
    def __init__(self) -> None:
        self.keys: dict[str, tuple[str, int | None]] = {}
        self.published: list[tuple[str, str]] = []

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.keys[key] = (value, ex)

    async def exists(self, key: str) -> int:
        return int(key in self.keys)

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1


async def _seed_job(database: Database, *, status: JobStatus = JobStatus.QUEUED) -> ResearchJob:
    async with database.session() as session:
        user = await get_or_create_user(session, "dev@mara.local")
        job = await research_service.create_job(
            session,
            user,
            ResearchCreate(question="Compare EdgeFace and GhostFaceNet on mobile devices."),
        )
        if status is not JobStatus.QUEUED:
            job.status = status.value
            await session.commit()
        return job


async def test_cancel_queued_job_immediately_marks_cancelled(
    app: FastAPI, client: httpx.AsyncClient, database: Database
) -> None:
    fake_redis = _FakeRedis()
    app.state.redis = fake_redis
    job = await _seed_job(database, status=JobStatus.QUEUED)

    response = await client.post(f"/api/v1/research/{job.id}/cancel")
    assert response.status_code == 202
    body = response.json()
    assert body["job_id"] == str(job.id)
    assert body["status"] == "cancelled"
    assert body["finished_at"] is not None

    cancel_key = CANCEL_KEY.format(job_id=str(job.id))
    assert cancel_key in fake_redis.keys
    assert fake_redis.keys[cancel_key][0] == "1"

    async with database.session() as session:
        events = list(
            await session.scalars(
                select(JobEvent.type).where(JobEvent.job_id == job.id).order_by(JobEvent.id)
            )
        )
        assert events == ["cancelled"]

    # If the worker picks up the job afterwards, it skips it cleanly.
    final = await job_service.execute_research_job(
        database, job.id, fake_run_research, timeout_s=5.0
    )
    assert final is JobStatus.CANCELLED


async def test_cancel_running_job_sets_signal_and_interrupts_graph(
    app: FastAPI,
    client: httpx.AsyncClient,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    app.state.redis = fake_redis
    job = await _seed_job(database, status=JobStatus.QUEUED)

    started_event = asyncio.Event()

    class SlowPlanner:
        async def run(self, state: Any, ctx: AgentContext) -> dict[str, Any]:
            started_event.set()
            await asyncio.sleep(30)
            return {
                "plan": ResearchPlan(
                    sub_questions=[SubQuestion(id="q1", text="t", queries=["q"])],
                )
            }

    monkeypatch.setitem(registry._AGENTS, "planner", SlowPlanner)
    monkeypatch.setattr(
        "app.orchestrator.graph.GraphConfig",
        lambda: GraphConfig(cancel_poll_s=0.02),
    )

    runner = graph_runner(
        llm_factory=lambda _: FakeLLM({"writer": "report"}),
        cancel=RedisCancelSignal(fake_redis),
    )

    worker_task = asyncio.create_task(
        job_service.execute_research_job(
            database,
            job.id,
            runner,
            timeout_s=10.0,
            cancel_signal=RedisCancelSignal(fake_redis),
        )
    )
    await asyncio.wait_for(started_event.wait(), timeout=2.0)

    cancel_resp = await client.post(f"/api/v1/research/{job.id}/cancel")
    assert cancel_resp.status_code == 202
    assert cancel_resp.json()["status"] == "running"

    final_status = await asyncio.wait_for(worker_task, timeout=3.0)
    assert final_status is JobStatus.CANCELLED

    get_resp = await client.get(f"/api/v1/research/{job.id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["status"] == "cancelled"


async def test_cancel_is_idempotent_for_already_cancelled_job(
    client: httpx.AsyncClient, database: Database
) -> None:
    job = await _seed_job(database, status=JobStatus.CANCELLED)

    response = await client.post(f"/api/v1/research/{job.id}/cancel")
    assert response.status_code == 202
    assert response.json()["status"] == "cancelled"

    async with database.session() as session:
        events = list(await session.scalars(select(JobEvent.type).where(JobEvent.job_id == job.id)))
        assert events == []


@pytest.mark.parametrize("terminal_status", [JobStatus.COMPLETED, JobStatus.FAILED])
async def test_cancel_terminal_job_returns_409_conflict(
    client: httpx.AsyncClient, database: Database, terminal_status: JobStatus
) -> None:
    job = await _seed_job(database, status=terminal_status)

    response = await client.post(f"/api/v1/research/{job.id}/cancel")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


async def test_cancel_unknown_job_returns_404(client: httpx.AsyncClient) -> None:
    response = await client.post(f"/api/v1/research/{uuid.uuid4()}/cancel")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
