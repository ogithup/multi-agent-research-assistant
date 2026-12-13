"""FR-03 end to end (S3-OG-3 graph + S3-MU-3 API side): real graph v2, Postgres
checkpointer, job_service and the approval service. LLM from the worker_e2e cassette."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from app import telemetry
from app.llm import LLMGateway
from app.models import JobEvent, JobStatus, Report, ResearchJob
from app.orchestrator.contracts import SourceType
from app.schemas.research import ResearchCreate
from app.services import job_service, research_service
from app.services.runner import graph_runner
from app.services.users import get_or_create_user
from tests.integration.fixture_tools import fixture_registry, load_scenario

pytestmark = pytest.mark.cassette("worker_e2e")


class Counting:
    def __init__(self, inner: Any) -> None:
        self.inner, self.roles = inner, []

    async def generate(self, **kw: Any) -> Any:
        self.roles.append(telemetry.current_llm_role())
        return await self.inner.generate(**kw)


async def test_job_pauses_for_plan_and_resumes_after_approval(
    cassette: Any, pg_database: Any, checkpointer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FEATURE_PLAN_APPROVAL", "true")
    provider = Counting(cassette)
    runner = graph_runner(
        llm_factory=lambda job: telemetry.instrument_gateway(
            LLMGateway(provider, budget_usd=job.params.max_budget_usd)
        ),
        tools=fixture_registry().registry,
        checkpointer=checkpointer,
    )
    async with pg_database.session() as s:
        user = await get_or_create_user(s, "approve@mara.local")
        job = await research_service.create_job(
            s,
            user,
            ResearchCreate(
                question=load_scenario()["query"],
                source_types=[SourceType.WEB],
                lang="tr",
                approve_plan=True,
            ),
        )

    status = await job_service.execute_research_job(pg_database, job.id, runner, timeout_s=120)
    assert status is JobStatus.AWAITING_APPROVAL
    assert provider.roles == ["planner"]  # stopped right after planning
    async with pg_database.session() as s:
        paused = await s.get(ResearchJob, job.id)
        assert paused is not None and paused.plan is not None
        plan = paused.plan
        user = await get_or_create_user(s, "approve@mara.local")
        await research_service.approve_plan(s, user, job.id, plan)

    status = await job_service.execute_research_job(pg_database, job.id, runner, timeout_s=120)
    assert status is JobStatus.COMPLETED
    assert provider.roles.count("planner") == 1  # resumed, not re-planned
    assert "writer" in provider.roles

    async with pg_database.session() as s:
        report = await s.scalar(select(Report).where(Report.job_id == job.id))
        types = (
            await s.scalars(
                select(JobEvent.type).where(JobEvent.job_id == job.id).order_by(JobEvent.id)
            )
        ).all()
    assert report is not None and "## Kaynakça" in report.markdown
    assert "awaiting_approval" in types and "plan_approved" in types
    assert types.index("awaiting_approval") < types.index("plan_approved")
