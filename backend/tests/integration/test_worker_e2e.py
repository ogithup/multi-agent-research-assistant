"""Uçtan uca: worker'ın izlediği gerçek yol (S2-FU-1).

    research_jobs satırı → execute_research_job → graph_runner → graph v1
    (Planner → N paralel Searcher → Reader → Analyst → Writer) → Postgres checkpointer
    → job_events + Redis Pub/Sub → reports / report_sources

LLM cevapları kasetten (cassettes/worker_e2e.json), araçlar fixture'dan; geri kalan her şey
gerçek kod ve gerçek Postgres/Redis.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import select

from app import telemetry
from app.agents.base import AgentContext
from app.llm import LLMGateway, LLMProviderError
from app.models import JobEvent, JobStatus, Report, ReportSource, ResearchJob
from app.orchestrator.contracts import AgentEvent, ResearchParams, SourceType
from app.orchestrator.events import RedisCancelSignal
from app.orchestrator.graph import ResearchJob as GraphJob
from app.orchestrator.graph import run_research
from app.schemas.research import ResearchCreate
from app.services import research_service
from app.services.job_service import execute_research_job
from app.services.runner import ResearchJobInput, graph_runner
from app.services.users import get_or_create_user
from app.telemetry.testing import RecordingTracer
from app.workers.publisher import RedisEventPublisher, channel_for_job
from tests.integration.fixture_tools import FixtureTools, fixture_registry, load_scenario

pytestmark = pytest.mark.cassette("worker_e2e")

QUESTION = load_scenario()["query"]
PARAMS = ResearchParams(source_types=[SourceType.WEB], lang="tr", max_budget_usd=1.0)


def _gateway(provider: Any, budget: float = 1.0) -> LLMGateway:
    return telemetry.instrument_gateway(LLMGateway(provider, budget_usd=budget))


async def _create_job(db: Any) -> uuid.UUID:
    async with db.session() as session:
        user = await get_or_create_user(session, "it@mara.local")
        body = ResearchCreate(question=QUESTION, source_types=[SourceType.WEB], lang="tr")
        job = await research_service.create_job(session, user, body)
        return job.id


async def _collect(pubsub: Any, until: str) -> list[dict[str, Any]]:
    got: list[dict[str, Any]] = []
    async with asyncio.timeout(10):
        while not got or got[-1]["type"] != until:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1)
            if msg:
                got.append(json.loads(msg["data"]))
    return got


async def test_job_completes_through_worker_path(
    cassette: Any, pg_database: Any, redis_client: Any, checkpointer: Any, tracer: RecordingTracer
) -> None:
    job_id = await _create_job(pg_database)
    tools = fixture_registry()
    runner = graph_runner(
        llm_factory=lambda job: _gateway(cassette, job.params.max_budget_usd),
        tools=tools.registry,
        checkpointer=checkpointer,
    )
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(channel_for_job(job_id))
    await pubsub.get_message(timeout=1)

    status = await execute_research_job(
        pg_database,
        job_id,
        runner,
        timeout_s=120,
        cancel_signal=RedisCancelSignal(redis_client),
        publisher=RedisEventPublisher(redis_client),
    )
    assert status is JobStatus.COMPLETED

    live = await _collect(pubsub, until="completed")
    await pubsub.aclose()

    async with pg_database.session() as s:
        job = await s.get(ResearchJob, job_id)
        report = await s.scalar(select(Report).where(Report.job_id == job_id))
        events = (
            await s.scalars(select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id))
        ).all()
        links = (
            (await s.scalars(select(ReportSource).where(ReportSource.report_id == report.id))).all()
            if report is not None
            else []
        )
    n_sources = len(links)

    # --- job + plan + maliyet ---
    assert job is not None and job.status == JobStatus.COMPLETED.value
    assert job.plan is not None and len(job.plan["sub_questions"]) >= 3
    assert float(job.cost_usd) > 0

    # --- rapor (Demo 2: kaynaklı, kaynakçalı, IJB-C korunmuş) ---
    assert report is not None and not report.partial
    assert "## Kaynakça" in report.markdown and "IJB-C" in report.markdown
    assert n_sources >= 3

    # --- olaylar: DB sırası = canlı akış (SSE Last-Event-ID buna dayanır) ---
    types = [e.type for e in events]
    assert types[0] == "agent_started" and types[-1] == "completed"
    assert [e.id for e in events] == sorted(e.id for e in events)
    # Canlı akış DB'deki olayların tamamını taşır. Paralel Searcher'lar aynı anda emit ettiğinden
    # yayın sırası id sırasından sapabilir (ör. 7 → 6); istemci sıralamayı id ile yapmalı.
    assert sorted(m["id"] for m in live) == [e.id for e in events]
    searchers = [
        e for e in events if e.type == "agent_started" and e.payload.get("agent") == "searcher"
    ]
    assert len(searchers) == len(job.plan["sub_questions"])  # paralel fan-out
    assert types.count("source_found") >= 3


async def test_trace_hierarchy_graph_v1(cassette: Any, tracer: RecordingTracer) -> None:
    """FU-2 ↔ graph v1: paralel Searcher span'leri ve generation'lar doğru yere düşüyor mu?"""
    tools = fixture_registry()
    ctx = AgentContext(llm=_gateway(cassette), tools=tools.registry)
    job = GraphJob("it-trace", "it-user", QUESTION, PARAMS)
    with telemetry.job_trace(job_id=job.job_id, user_id=job.user_id, question=QUESTION) as h:
        final = await run_research(job, ctx)
        telemetry.finish_job(h, final)

    trace = tracer.trace("it-trace")
    names = [c.name for c in trace.children if c.kind == "span"]
    assert names[0] == "planner" and names[-1] == "writer"
    assert names.count("searcher") == len(final["plan"].sub_questions)
    assert "reader" in names
    assert all(s.parent is trace for s in tracer.find("span", "searcher"))
    assert tracer.one("generation", "llm.planner").path == "research > planner > llm.planner"
    # Writer v1 asks the model twice: the summary and the limitations.
    writer_calls = tracer.find("generation", "llm.writer")
    assert len(writer_calls) == 2
    assert all(g.path == "research > writer > llm.writer" for g in writer_calls)
    assert trace.output["cost_usd"] == pytest.approx(final["cost"].total_usd, abs=1e-6)
    assert trace.metadata["status"] == "completed"


@pytest.mark.xfail(
    reason="execute_research_job henüz telemetry.job_trace açmıyor (Muhammed, job_service.py)",
    strict=False,
)
async def test_worker_path_creates_langfuse_trace(
    cassette: Any, pg_database: Any, tracer: RecordingTracer
) -> None:
    job_id = await _create_job(pg_database)
    runner = graph_runner(
        llm_factory=lambda job: _gateway(cassette), tools=fixture_registry().registry
    )
    await execute_research_job(pg_database, job_id, runner, timeout_s=120)
    assert tracer.trace(str(job_id)).metadata.get("status") == "completed"


async def test_resume_from_checkpoint_skips_finished_steps(
    cassette: Any, checkpointer: Any, tracer: RecordingTracer
) -> None:
    """NFR-06: writer çökerse, aynı job tekrar koşunca planner/searcher yeniden çalışmaz."""

    class WorkerDied(BaseException):  # noqa: N818 - a crash, not an error an agent may handle
        """Not an Exception: agents (e.g. the Writer's LLM fallbacks) must not swallow it."""

    class Counting:
        def __init__(self, inner: Any, fail_role: str | None) -> None:
            self.inner, self.fail_role, self.roles = inner, fail_role, []

        async def generate(self, **kw: Any) -> Any:
            role = telemetry.current_llm_role()
            self.roles.append(role)
            if role == self.fail_role:
                raise WorkerDied("worker öldü")
            return await self.inner.generate(**kw)

    async def no_sleep(_: float) -> None:
        return None

    job = GraphJob(f"it-resume-{uuid.uuid4().hex[:8]}", "it-user", QUESTION, PARAMS)
    crashing = Counting(cassette, fail_role="writer")
    ctx1 = AgentContext(
        llm=telemetry.instrument_gateway(LLMGateway(crashing, sleep=no_sleep)),
        tools=fixture_registry().registry,
    )
    with pytest.raises(WorkerDied):
        await run_research(job, ctx1, checkpointer=checkpointer)
    assert "planner" in crashing.roles

    healthy = Counting(cassette, fail_role=None)
    ctx2 = AgentContext(llm=_gateway(healthy), tools=fixture_registry().registry)
    final = await run_research(job, ctx2, checkpointer=checkpointer)

    assert final["report"] is not None
    assert "planner" not in healthy.roles and "writer" in healthy.roles
    assert final["cost"].total_usd > 0  # ilk koşunun maliyeti korunur (bütçe)


async def test_cancel_mid_run_stores_partial_state(
    cassette: Any, pg_database: Any, redis_client: Any
) -> None:
    """FR-16: iptal bayrağı koşu sırasında set edilir, job ≤ birkaç sn içinde cancelled olur."""
    job_id = await _create_job(pg_database)
    cancel = RedisCancelSignal(redis_client)

    class CancelDuringPlanner:
        async def generate(self, **kw: Any) -> Any:
            resp = await cassette.generate(**kw)
            if telemetry.current_llm_role() == "planner":
                await cancel.request(str(job_id))
                await asyncio.sleep(3)  # watcher 1 sn'de bir bakar
            return resp

    runner = graph_runner(
        llm_factory=lambda job: _gateway(CancelDuringPlanner()),
        tools=fixture_registry().registry,
        cancel=cancel,
    )
    status = await execute_research_job(
        pg_database, job_id, runner, timeout_s=60, cancel_signal=cancel
    )
    assert status is JobStatus.CANCELLED
    async with pg_database.session() as s:
        job = await s.get(ResearchJob, job_id)
        report = await s.scalar(select(Report).where(Report.job_id == job_id))
    assert job is not None and job.status == JobStatus.CANCELLED.value
    assert report is None


async def test_unreachable_source_is_reported_not_fatal(cassette: Any) -> None:
    blocked = {r["url"] for r in load_scenario()["search_results"][:2]}
    events: list[AgentEvent] = []

    async def emit(e: AgentEvent) -> None:
        events.append(e)

    tools: FixtureTools = fixture_registry(blocked=blocked)
    ctx = AgentContext(llm=_gateway(cassette), tools=tools.registry, emit=emit)
    final = await run_research(GraphJob("it-blocked", "u", QUESTION, PARAMS), ctx)

    tried = blocked & set(tools.read_urls)
    assert tried, "engellenen kaynaklar hiç okunmaya çalışılmadı"
    report = final["report"]
    assert report is not None
    assert tried <= set(report.inaccessible_sources)
    assert any(e.agent == "reader" and e.ref in tried for e in final["errors"])
    assert events[-1].type == "completed"


async def test_llm_outage_fails_job_with_error_trace(tracer: RecordingTracer) -> None:
    """Sağlayıcı tamamen çökerse: planner fallback'e düşer, writer çöker, job failed."""

    class Down:
        async def generate(self, **_: Any) -> Any:
            raise LLMProviderError("503")

    async def no_sleep(_: float) -> None:
        return None

    events: list[AgentEvent] = []

    async def emit(e: AgentEvent) -> None:
        events.append(e)

    gateway = telemetry.instrument_gateway(LLMGateway(Down(), sleep=no_sleep))
    ctx = AgentContext(llm=gateway, tools=fixture_registry().registry, emit=emit)
    job = GraphJob("it-down", "u", QUESTION, PARAMS)
    with (
        pytest.raises(LLMProviderError),
        telemetry.job_trace(job_id=job.job_id, user_id="u", question=QUESTION),
    ):
        await run_research(job, ctx)

    assert events[-1].type == "failed"
    assert tracer.trace("it-down").metadata["status"] == "failed"
    assert tracer.one("span", "writer").level == "ERROR"
    assert all(g.level == "ERROR" for g in tracer.find("generation"))


def test_runner_input_matches_graph_job() -> None:
    """runner ↔ graph sözleşmesi: alan adları ayrışırsa burada kırılsın."""
    assert set(ResearchJobInput.model_fields) >= {"job_id", "user_id", "question", "params"}
