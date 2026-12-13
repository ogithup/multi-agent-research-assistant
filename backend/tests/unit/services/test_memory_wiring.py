"""S3-MU-2: long-term memory is wired into the runner and the job lifecycle."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select

from app.agents.base import AgentContext
from app.agents.planner.agent import MEMORY_KEY
from app.core.config import Settings
from app.db.session import Database
from app.models import JobStatus, Report
from app.orchestrator import graph
from app.schemas.research import ResearchCreate
from app.services import job_service, research_service
from app.services.fake_runner import run_research as fake_run_research
from app.services.runner import ResearchJobInput, graph_runner
from app.services.users import get_or_create_user
from app.workers.worker import run_research_job, shutdown, startup

RELATED = [{"question": "EdgeFace vs MobileFaceNet?", "summary": "EdgeFace is smaller."}]


class FakeMemory:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.recalled: list[dict[str, str]] = []
        self.remembered: list[uuid.UUID] = []

    async def settings_for(self, *, user_id: str, question: str, job_id: str) -> dict[str, Any]:
        self.recalled.append({"user_id": user_id, "question": question, "job_id": job_id})
        return {MEMORY_KEY: RELATED}

    async def remember(self, report_id: uuid.UUID) -> bool:
        if self.fail:
            raise RuntimeError("ollama down")
        self.remembered.append(report_id)
        return True


async def test_graph_runner_hands_related_reports_to_the_planner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, AgentContext] = {}

    async def fake_run_research(job: Any, ctx: AgentContext, **_: Any) -> Any:
        seen["ctx"] = ctx
        raise RuntimeError("stop after context is built")

    monkeypatch.setattr(graph, "run_research", fake_run_research)
    memory = FakeMemory()
    runner = graph_runner(llm_factory=lambda job: object(), tools=object(), memory=memory)  # type: ignore[arg-type,return-value]

    async def emit(_: Any) -> None:
        return None

    job = ResearchJobInput(job_id=str(uuid.uuid4()), user_id=str(uuid.uuid4()), question="q?")
    with pytest.raises(RuntimeError):
        await runner(job, emit)
    assert seen["ctx"].settings == {MEMORY_KEY: RELATED}
    assert memory.recalled == [{"user_id": job.user_id, "question": "q?", "job_id": job.job_id}]


async def _seed_job(database: Database) -> uuid.UUID:
    async with database.session() as session:
        user = await get_or_create_user(session, "dev@mara.local")
        job = await research_service.create_job(
            session, user, ResearchCreate(question="Compare EdgeFace and GhostFaceNet.")
        )
        return job.id


@pytest.mark.parametrize("fail", [False, True], ids=["stored", "memory-down"])
async def test_worker_remembers_each_new_report(
    database: Database, settings: Settings, fail: bool
) -> None:
    job_id = await _seed_job(database)
    memory = FakeMemory(fail=fail)
    ctx: dict[str, Any] = {
        "settings": settings,
        "db": database,
        "runner": fake_run_research,
        "memory": memory,
    }
    await startup(ctx)
    try:
        status = await run_research_job(ctx, str(job_id))
    finally:
        await shutdown(ctx)

    # A memory failure never fails the job.
    assert status == JobStatus.COMPLETED.value
    async with database.session() as s:
        report = (await s.execute(select(Report).where(Report.job_id == job_id))).scalar_one()
    assert memory.remembered == ([] if fail else [report.id])


async def test_hook_is_optional(database: Database) -> None:
    job_id = await _seed_job(database)
    status = await job_service.execute_research_job(
        database, job_id, fake_run_research, timeout_s=30
    )
    assert status is JobStatus.COMPLETED
