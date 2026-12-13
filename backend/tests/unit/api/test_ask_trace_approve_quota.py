"""S3-MU-3: POST /reports/{id}/ask, GET /reports/{id}/trace, POST /research/{id}/plan/approve,
user quota (SQLite, no LLM)."""

from __future__ import annotations

import time
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.core.config import Settings
from app.db.session import Database
from app.models import JobEvent, JobStatus, Report, ReportSource, ResearchJob, Source, User
from app.orchestrator.graph import PlanApprovalRequiredError
from app.services import job_service
from app.services.followup_service import ExtractiveAnswerer, Passage
from app.services.runner import ResearchJobInput, RunnerResult
from app.services.users import get_or_create_user

QUESTION = "Compare EdgeFace and GhostFaceNet on mobile devices."
PLAN = {
    "sub_questions": [
        {"id": "q1", "text": "EdgeFace LFW and IJB-C?", "queries": ["EdgeFace LFW"]},
        {"id": "q2", "text": "GhostFaceNet params?", "queries": ["GhostFaceNet params"]},
    ],
    "rationale": "",
}


class FakeQueue:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> None:
        self.jobs.append((function, args, kwargs))


@pytest.fixture
def queue(app: FastAPI) -> FakeQueue:
    q = FakeQueue()
    app.state.arq_pool = q
    return q


async def _dev_user(db: Database, settings: Settings) -> User:
    async with db.session() as s:
        return await get_or_create_user(s, settings.DEV_USER_EMAIL)


async def _job(db: Database, user: User, **kw: Any) -> ResearchJob:
    async with db.session() as s:
        job = ResearchJob(user_id=user.id, question=QUESTION, params={"max_budget_usd": 1.0}, **kw)
        s.add(job)
    return job


# ---------------- quota (FR-18) ----------------
async def test_job_count_quota(
    client: httpx.AsyncClient, database: Database, settings: Settings, queue: FakeQueue
) -> None:
    user = await _dev_user(database, settings)
    async with database.session() as s:
        (await s.get(User, user.id)).quota = 2  # type: ignore[union-attr]
    body = {"question": QUESTION, "max_budget_usd": 0.1}
    assert (await client.post("/api/v1/research", json=body)).status_code == 202
    assert (await client.post("/api/v1/research", json=body)).status_code == 202
    r = await client.post("/api/v1/research", json=body)
    assert r.status_code == 429
    err = r.json()["error"]
    assert err["code"] == "QUOTA_EXCEEDED"
    assert err["details"]["limit_jobs"] == 2 and err["details"]["used_jobs"] == 2
    assert len(queue.jobs) == 2


async def test_daily_budget_quota_reserves_open_jobs(
    client: httpx.AsyncClient, database: Database, settings: Settings, queue: FakeQueue
) -> None:
    settings.DAILY_USER_QUOTA_USD = 1.0
    user = await _dev_user(database, settings)
    # Finished job that spent 0.4 $; a running one that may still spend up to 0.5 $.
    await _job(database, user, status=JobStatus.COMPLETED.value, cost_usd=Decimal("0.4"))
    await _job(database, user, status=JobStatus.RUNNING.value, cost_usd=Decimal("0"))
    # Its params ask 1.0 $ budget → reserved = 1.0; limit already reached.
    r = await client.post("/api/v1/research", json={"question": QUESTION, "max_budget_usd": 0.1})
    assert r.status_code == 429
    assert r.json()["error"]["details"]["committed_usd"] == 1.4


async def test_old_jobs_do_not_count(
    client: httpx.AsyncClient, database: Database, settings: Settings, queue: FakeQueue
) -> None:
    from datetime import timedelta

    from app.db.base import utcnow

    user = await _dev_user(database, settings)
    async with database.session() as s:
        (await s.get(User, user.id)).quota = 1  # type: ignore[union-attr]
    await _job(
        database,
        user,
        status="completed",
        cost_usd=Decimal("4.9"),
        created_at=utcnow() - timedelta(hours=25),
    )
    r = await client.post("/api/v1/research", json={"question": QUESTION, "max_budget_usd": 0.5})
    assert r.status_code == 202, r.text


# ---------------- plan approval (FR-03) ----------------
async def test_pause_store_approve_and_resume_with_edited_plan(
    client: httpx.AsyncClient, database: Database, settings: Settings, queue: FakeQueue
) -> None:
    user = await _dev_user(database, settings)
    job = await _job(database, user)
    seen: list[ResearchJobInput] = []

    async def pausing_runner(job_input: ResearchJobInput, emit: Any) -> RunnerResult:
        seen.append(job_input)
        if job_input.approved_plan is None:
            from app.orchestrator.contracts import CostLedger, ResearchPlan

            raise PlanApprovalRequiredError(
                {"plan": ResearchPlan.model_validate(PLAN), "cost": CostLedger(total_usd=0.01)}  # type: ignore[typeddict-item]
            )
        return RunnerResult(markdown="# Rapor [1]", cost_usd=0.2)

    status = await job_service.execute_research_job(database, job.id, pausing_runner, timeout_s=30)
    assert status is JobStatus.AWAITING_APPROVAL
    r = await client.get(f"/api/v1/research/{job.id}")
    assert r.json()["status"] == "awaiting_approval"
    assert [q["id"] for q in r.json()["plan"]["sub_questions"]] == ["q1", "q2"]
    # A worker that picks it up again (retry) must not run it before approval.
    again = await job_service.execute_research_job(database, job.id, pausing_runner, timeout_s=30)
    assert again is JobStatus.AWAITING_APPROVAL and len(seen) == 1

    edited = {**PLAN, "sub_questions": [{**PLAN["sub_questions"][0], "text": "Only EdgeFace?"}]}
    r = await client.post(f"/api/v1/research/{job.id}/plan/approve", json={"plan": edited})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued"
    assert queue.jobs == [
        ("run_research_job", (str(job.id),), {"_job_id": f"research:{job.id}:approved"})
    ]

    status = await job_service.execute_research_job(database, job.id, pausing_runner, timeout_s=30)
    assert status is JobStatus.COMPLETED
    assert seen[-1].approved_plan is not None
    assert [q["text"] for q in seen[-1].approved_plan["sub_questions"]] == ["Only EdgeFace?"]
    async with database.session() as s:
        types = (
            await s.scalars(
                select(JobEvent.type).where(JobEvent.job_id == job.id).order_by(JobEvent.id)
            )
        ).all()
    assert types[0] == "awaiting_approval" and "plan_approved" in types


async def test_approve_rejects_wrong_state_and_invalid_plan(
    client: httpx.AsyncClient, database: Database, settings: Settings, queue: FakeQueue
) -> None:
    user = await _dev_user(database, settings)
    running = await _job(database, user, status=JobStatus.RUNNING.value)
    r = await client.post(f"/api/v1/research/{running.id}/plan/approve", json={"plan": PLAN})
    assert r.status_code == 409

    paused = await _job(database, user, status=JobStatus.AWAITING_APPROVAL.value, plan=PLAN)
    r = await client.post(
        f"/api/v1/research/{paused.id}/plan/approve", json={"plan": {"sub_questions": []}}
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_PLAN"
    assert queue.jobs == []

    r = await client.post(f"/api/v1/research/{uuid.uuid4()}/plan/approve", json={"plan": PLAN})
    assert r.status_code == 404


async def test_cancel_paused_job_is_immediate(
    client: httpx.AsyncClient, database: Database, settings: Settings
) -> None:
    user = await _dev_user(database, settings)
    paused = await _job(database, user, status=JobStatus.AWAITING_APPROVAL.value, plan=PLAN)
    r = await client.post(f"/api/v1/research/{paused.id}/cancel")
    assert r.status_code == 202 and r.json()["status"] == "cancelled"


# ---------------- report fixtures ----------------
async def _report(database: Database, user: User) -> tuple[uuid.UUID, uuid.UUID]:
    async with database.session() as s:
        job = ResearchJob(
            user_id=user.id, question=QUESTION, params={}, status="completed", plan=PLAN
        )
        edge = Source(
            url=f"https://arxiv.org/abs/{uuid.uuid4().hex[:6]}", title="EdgeFace", type="arxiv"
        )
        ghost = Source(
            url=f"https://example.org/{uuid.uuid4().hex[:6]}", title="GhostFaceNets", type="web"
        )
        report = Report(
            job=job,
            title=QUESTION,
            markdown=(
                "# Rapor\n\n## Bulgular\n\nEdgeFace LFW üzerinde 99.73% doğruluk elde eder [1].\n\n"
                "GhostFaceNet yaklaşık 4M parametreye sahiptir [2].\n\n## Kaynakça\n[1] a\n[2] b\n"
            ),
        )
        report.sources = [ReportSource(source=edge, n=1), ReportSource(source=ghost, n=2)]
        now = time.time()
        events = [
            JobEvent(job=job, type="agent_started", payload={"agent": "planner"}),
            JobEvent(
                job=job,
                type="agent_finished",
                payload={
                    "agent": "planner",
                    "duration_ms": 1200,
                    "tokens": 900,
                    "cost_usd": 0.004,
                    "ts": now - 10,
                    "sub_questions": [{"id": "q1", "question": "EdgeFace LFW?"}],
                },
            ),
            JobEvent(
                job=job,
                type="agent_finished",
                payload={
                    "agent": "searcher",
                    "sub_question_id": "q1",
                    "duration_ms": 3000,
                    "tokens": 0,
                    "cost_usd": 0.0,
                    "found": 7,
                    "ts": now - 6,
                },
            ),
            JobEvent(
                job=job,
                type="agent_finished",
                payload={
                    "agent": "writer",
                    "duration_ms": 5000,
                    "tokens": 4000,
                    "cost_usd": 0.03,
                    "ts": now,
                    "error": "TimeoutError",
                },
            ),
        ]
        s.add_all([job, edge, ghost, report, *events])
        await s.flush()
        return report.id, job.id


# ---------------- trace (FR-20) ----------------
async def test_trace_lists_agent_steps(
    client: httpx.AsyncClient, database: Database, settings: Settings
) -> None:
    user = await _dev_user(database, settings)
    report_id, job_id = await _report(database, user)
    r = await client.get(f"/api/v1/reports/{report_id}/trace")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["trace_id"] == str(job_id)
    steps = body["steps"]
    assert [s["agent"] for s in steps] == ["planner", "searcher", "writer"]
    planner, searcher, writer = steps
    assert planner["duration_ms"] == 1200 and planner["tokens"] == 900
    assert planner["input_preview"] == QUESTION
    assert planner["output_preview"].startswith("1 alt soru")
    assert searcher["input_preview"] == "q1: EdgeFace LFW and IJB-C?"
    assert searcher["output_preview"] == '{"found": 7}'
    assert writer["cost_usd"] == 0.03 and "TimeoutError" in writer["output_preview"]


async def test_trace_of_someone_elses_report_is_404(
    client: httpx.AsyncClient, database: Database
) -> None:
    async with database.session() as s:
        stranger = User(email="stranger@mara.local")
        s.add(stranger)
    report_id, _ = await _report(database, stranger)
    assert (await client.get(f"/api/v1/reports/{report_id}/trace")).status_code == 404
    r = await client.post(f"/api/v1/reports/{report_id}/ask", json={"question": "LFW?"})
    assert r.status_code == 404


# ---------------- ask (FR-14) ----------------
class RecordingAnswerer:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.passages: list[Passage] = []

    async def answer(
        self, *, report_question: str, question: str, passages: list[Passage]
    ) -> tuple[str, float]:
        self.passages = passages
        return self.reply, 0.0012


async def test_ask_answers_from_report_sources_and_drops_unknown_citations(
    app: FastAPI, client: httpx.AsyncClient, database: Database, settings: Settings
) -> None:
    user = await _dev_user(database, settings)
    report_id, _ = await _report(database, user)
    answerer = RecordingAnswerer("EdgeFace LFW'de %99,73 [1]. Uydurma [9].")
    app.state.answerer = answerer
    r = await client.post(
        f"/api/v1/reports/{report_id}/ask", json={"question": "EdgeFace LFW sonucu?"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer_markdown"] == "EdgeFace LFW'de %99,73 [1]. Uydurma."
    assert [s["n"] for s in body["sources"]] == [1] and body["sources"][0]["title"] == "EdgeFace"
    assert body["cost_usd"] == 0.0012
    # SQLite has no hybrid search: the report's own cited paragraphs are the passages,
    # best match first.
    assert answerer.passages[0].n == 1 and "99.73" in answerer.passages[0].text


async def test_extractive_answerer_without_llm(
    app: FastAPI, client: httpx.AsyncClient, database: Database, settings: Settings
) -> None:
    user = await _dev_user(database, settings)
    report_id, _ = await _report(database, user)
    app.state.answerer = ExtractiveAnswerer()
    r = await client.post(
        f"/api/v1/reports/{report_id}/ask", json={"question": "GhostFaceNet parametre?"}
    )
    body = r.json()
    assert body["answer_markdown"].endswith("[2]") and "4M" in body["answer_markdown"]
    assert body["cost_usd"] == 0.0
