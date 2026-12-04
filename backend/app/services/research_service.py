"""Research job lifecycle: create, read, run (Sprint 1: in-process BackgroundTasks)."""

from __future__ import annotations

import asyncio
import time
import uuid
from decimal import Decimal
from typing import Any

import structlog
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.base import EmitFn
from app.core.errors import NotFoundError
from app.db.base import utcnow
from app.db.session import Database
from app.models import JobEvent, JobStatus, Report, ReportSource, ResearchJob, Source, User
from app.orchestrator.contracts import AgentEvent, ResearchParams
from app.schemas.research import JobError, ResearchCreate, ResearchJobRead
from app.services.runner import ResearchJobInput, ResearchRunner, RunnerResult, RunnerSource
from app.telemetry import metrics
from app.telemetry.context import bind_job

logger = structlog.get_logger(__name__)

ERROR_MESSAGE_MAX = 500
# The service writes the terminal events itself (they need report_id / job state).
_TERMINAL_EVENTS = {"completed", "failed"}


async def create_job(session: AsyncSession, user: User, body: ResearchCreate) -> ResearchJob:
    job = ResearchJob(
        user_id=user.id,
        question=body.question,
        params=body.to_params().model_dump(mode="json"),
        status=JobStatus.QUEUED.value,
    )
    session.add(job)
    # Commit now: the background task opens its own session and must see the row.
    await session.commit()
    return job


async def get_job(session: AsyncSession, user: User, job_id: uuid.UUID) -> ResearchJob:
    job = await session.scalar(
        select(ResearchJob)
        .options(selectinload(ResearchJob.report))
        .where(
            ResearchJob.id == job_id,
            ResearchJob.user_id == user.id,
            ResearchJob.deleted_at.is_(None),
        )
    )
    if job is None:
        raise NotFoundError("Research job not found", details={"job_id": str(job_id)})
    return job


def to_read(job: ResearchJob) -> ResearchJobRead:
    return ResearchJobRead(
        job_id=job.id,
        status=JobStatus(job.status),
        report_id=job.report.id if job.report is not None else None,
        cost_usd=float(job.cost_usd),
        question=job.question,
        params=ResearchParams.model_validate(job.params),
        plan=job.plan,
        error=JobError.model_validate(job.error) if job.error else None,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def make_event_sink(db: Database, job_id: uuid.UUID) -> EmitFn:
    """``emit`` for AgentContext: persist pipeline events to ``job_events``.

    ``job_events.id`` is the SSE ``Last-Event-ID``; S2-MU-2 adds Redis Pub/Sub on top.
    """

    async def emit(event: AgentEvent) -> None:
        if event.type in _TERMINAL_EVENTS:
            return
        payload: dict[str, Any] = jsonable_encoder({**event.data, "ts": time.time()})
        try:
            async with db.session() as session:
                session.add(JobEvent(job_id=job_id, type=event.type, payload=payload))
        except Exception:
            # Progress events are best effort; they must never fail the job.
            logger.warning("job_event_write_failed", event_type=event.type, exc_info=True)

    return emit


def _upsert_source_stmt(dialect_name: str, values: dict[str, Any]) -> Any:
    """``INSERT ... ON CONFLICT (url) DO UPDATE`` for the ``sources`` table.

    PostgreSQL is the real target; SQLite (unit tests) understands the same syntax.
    Existing values win; a missing title/doi is filled in, ``fetched_at`` is set once.
    """
    if dialect_name == "postgresql":
        insert_fn: Any = postgresql.insert
    elif dialect_name == "sqlite":
        insert_fn = sqlite.insert
    else:
        raise NotImplementedError(f"source upsert is not supported on {dialect_name!r}")
    stmt = insert_fn(Source).values(**values)
    return stmt.on_conflict_do_update(
        index_elements=[Source.url],
        set_={
            "title": func.coalesce(stmt.excluded.title, Source.title),
            "doi": func.coalesce(stmt.excluded.doi, Source.doi),
            "fetched_at": func.coalesce(Source.fetched_at, stmt.excluded.fetched_at),
        },
    ).returning(Source.id)


async def _upsert_sources(session: AsyncSession, result: RunnerResult) -> list[tuple[int, Source]]:
    """Sources are shared across users: reuse an existing row with the same URL.

    Uses a single atomic ``INSERT ... ON CONFLICT`` per URL. The old
    "SELECT, then INSERT" raced when two jobs found the same URL at the same time
    (``uq_sources_url`` violation -> PERSISTENCE_ERROR, issue #36). URLs are written
    in sorted order so concurrent transactions always take row locks in the same
    order and cannot deadlock each other.
    """
    items: list[RunnerSource] = []
    seen_urls: set[str] = set()
    for item in sorted(result.sources, key=lambda s: s.n):
        if item.url in seen_urls:
            continue
        seen_urls.add(item.url)
        items.append(item)

    dialect_name = session.get_bind().dialect.name
    now = utcnow()
    ids_by_url: dict[str, uuid.UUID] = {}
    for item in sorted(items, key=lambda s: s.url):
        values = {
            "url": item.url,
            "type": item.type.value,
            "title": item.title or None,
            "doi": item.doi or None,
            "fetched_at": now,
        }
        source_id = await session.scalar(_upsert_source_stmt(dialect_name, values))
        if source_id is None:  # pragma: no cover - RETURNING always yields a row
            raise RuntimeError(f"source upsert returned no row for {item.url}")
        ids_by_url[item.url] = source_id

    if not ids_by_url:
        return []
    # populate_existing: refresh instances already in the identity map with the merged row.
    rows = await session.scalars(
        select(Source)
        .where(Source.id.in_(list(ids_by_url.values())))
        .execution_options(populate_existing=True)
    )
    by_id = {source.id: source for source in rows}
    return [(item.n, by_id[ids_by_url[item.url]]) for item in items]


async def _mark_running(db: Database, job_id: uuid.UUID) -> ResearchJobInput | None:
    async with db.session() as session:
        job = await session.get(ResearchJob, job_id)
        if job is None or JobStatus(job.status) is not JobStatus.QUEUED:
            return None
        job.status = JobStatus.RUNNING.value
        job.started_at = utcnow()
        return ResearchJobInput(
            job_id=str(job.id),
            user_id=str(job.user_id),
            question=job.question,
            params=ResearchParams.model_validate(job.params),
        )


async def _store_result(db: Database, job_id: uuid.UUID, result: RunnerResult) -> uuid.UUID:
    async with db.session() as session:
        job = await session.get(ResearchJob, job_id, with_for_update=True)
        if job is None:
            raise NotFoundError("Research job disappeared while running")
        linked = await _upsert_sources(session, result)
        report = Report(
            job_id=job.id,
            title=job.question[:200],
            markdown=result.markdown,
            summary=result.summary,
        )
        report.sources = [ReportSource(source=source, n=n) for n, source in linked]
        session.add(report)
        await session.flush()

        job.status = JobStatus.COMPLETED.value
        job.finished_at = utcnow()
        job.cost_usd = Decimal(str(round(result.cost_usd, 4)))
        if result.plan is not None:
            job.plan = result.plan
        session.add(
            JobEvent(
                job_id=job.id,
                type="completed",
                payload={
                    "report_id": str(report.id),
                    "total_cost_usd": result.cost_usd,
                    "ts": time.time(),
                },
            )
        )
        return report.id


async def _store_failure(db: Database, job_id: uuid.UUID, code: str, message: str) -> None:
    message = message[:ERROR_MESSAGE_MAX]
    async with db.session() as session:
        job = await session.get(ResearchJob, job_id)
        if job is None:
            return
        job.status = JobStatus.FAILED.value
        job.finished_at = utcnow()
        job.error = {"code": code, "message": message}
        session.add(
            JobEvent(
                job_id=job.id,
                type="failed",
                payload={"error_code": code, "message": message, "ts": time.time()},
            )
        )


def _record_metrics(status: JobStatus, depth: str, started: float, cost: float) -> None:
    try:
        metrics.JOBS_TOTAL.labels(status=status.value).inc()
        metrics.JOB_DURATION.labels(depth=depth).observe(time.monotonic() - started)
        if status is JobStatus.COMPLETED:
            metrics.JOB_COST.labels(depth=depth).observe(cost)
    except Exception:  # metrics must never break a job
        logger.warning("job_metrics_failed", exc_info=True)


async def run_job(
    db: Database, job_id: uuid.UUID, runner: ResearchRunner, *, timeout_s: float
) -> None:
    """Execute one job end to end. Never raises: failures are stored on the job."""
    job_input = await _mark_running(db, job_id)
    if job_input is None:
        logger.info("job_skipped", job_id=str(job_id), reason="not queued")
        return

    with bind_job(job_input.job_id, job_input.user_id):
        started = time.monotonic()
        depth = job_input.params.depth.value
        logger.info("job_started", depth=depth)
        try:
            result = await asyncio.wait_for(
                runner(job_input, make_event_sink(db, job_id)), timeout=timeout_s
            )
        except TimeoutError:
            logger.warning("job_failed", error_code="TIMEOUT")
            await _store_failure(db, job_id, "TIMEOUT", f"Job exceeded {timeout_s:g}s")
            _record_metrics(JobStatus.FAILED, depth, started, 0.0)
            return
        except Exception as exc:
            code = (
                "BUDGET_EXCEEDED" if type(exc).__name__ == "BudgetExceededError" else "RUNNER_ERROR"
            )
            logger.error("job_failed", error_code=code, exc_info=True)
            await _store_failure(db, job_id, code, f"{type(exc).__name__}: {exc}")
            _record_metrics(JobStatus.FAILED, depth, started, 0.0)
            return

        try:
            report_id = await _store_result(db, job_id, result)
        except Exception as exc:
            logger.error("job_failed", error_code="PERSISTENCE_ERROR", exc_info=True)
            await _store_failure(db, job_id, "PERSISTENCE_ERROR", type(exc).__name__)
            _record_metrics(JobStatus.FAILED, depth, started, 0.0)
            return

        _record_metrics(JobStatus.COMPLETED, depth, started, result.cost_usd)
        logger.info("job_completed", report_id=str(report_id), cost_usd=result.cost_usd)
