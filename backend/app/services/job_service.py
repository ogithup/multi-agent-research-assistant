"""ARQ job queueing, lifecycle state machine and SSE event publishing (S2-MU-1, S2-MU-2).

Transitions a research job through::

    queued -> running -> completed | failed | cancelled

When ``allow_resume=True`` (ARQ worker retry after an unexpected crash), a job
already in ``running`` state is resumed from its last LangGraph checkpoint rather
than skipped.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from decimal import Decimal
from typing import Any, Protocol

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app import telemetry
from app.agents.base import EmitFn
from app.core.errors import NotFoundError
from app.db.base import utcnow
from app.db.session import Database
from app.models import JobEvent, JobStatus, Report, ReportSource, ResearchJob, Source
from app.orchestrator.contracts import AgentEvent, ResearchParams
from app.orchestrator.events import CancelSignal
from app.orchestrator.graph import JobCancelledError, PlanApprovalRequiredError
from app.services.runner import ResearchJobInput, ResearchRunner, RunnerResult, RunnerSource
from app.telemetry import metrics
from app.workers.publisher import EventPublisher, persist_and_publish_event

logger = structlog.get_logger(__name__)

ARQ_JOB_NAME = "run_research_job"
ERROR_MESSAGE_MAX = 500
# Terminal events are written by the persistence helpers so they carry report_id / final status.
_TERMINAL_EVENTS = {"completed", "failed", "cancelled"}


class ArqQueue(Protocol):
    """Minimal protocol satisfied by ``arq.connections.ArqRedis`` and test fakes."""

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> Any: ...


async def enqueue_research_job(queue: ArqQueue, job_id: uuid.UUID, *, attempt: str = "") -> Any:
    """Push a research job onto the ARQ Redis queue.

    ``attempt`` makes the ARQ id unique for a second run of the same job (after plan
    approval): ARQ keeps finished results under their id and would drop a duplicate.
    """
    job_key = f"research:{job_id}" + (f":{attempt}" if attempt else "")
    return await queue.enqueue_job(ARQ_JOB_NAME, str(job_id), _job_id=job_key)


def make_event_sink(
    db: Database,
    job_id: uuid.UUID,
    *,
    publisher: EventPublisher | None = None,
) -> EmitFn:
    """``emit`` for AgentContext: persist to ``job_events`` and broadcast over Redis Pub/Sub."""

    async def emit(event: AgentEvent) -> None:
        if event.type in _TERMINAL_EVENTS:
            return
        payload: dict[str, Any] = {**event.data, "ts": time.time()}
        await persist_and_publish_event(db, job_id, event.type, payload, publisher=publisher)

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


async def acquire_job(
    db: Database, job_id: uuid.UUID, *, allow_resume: bool = False
) -> tuple[ResearchJobInput | None, JobStatus | None]:
    """Transition ``queued -> running`` (or resume ``running`` on worker recovery)."""
    async with db.session() as session:
        job = await session.get(ResearchJob, job_id, with_for_update=True)
        if job is None:
            return None, None
        current = JobStatus(job.status)
        if current.is_terminal:
            return None, current
        if current is JobStatus.AWAITING_APPROVAL:
            return None, current  # only POST /plan/approve may continue it
        if current is JobStatus.RUNNING and not allow_resume:
            return None, current
        # Queued again after the user approved the plan (FR-03): it already started once.
        approved = current is JobStatus.QUEUED and job.started_at is not None
        if current is JobStatus.QUEUED:
            job.status = JobStatus.RUNNING.value
            job.started_at = job.started_at or utcnow()
        return (
            ResearchJobInput(
                job_id=str(job.id),
                user_id=str(job.user_id),
                question=job.question,
                params=ResearchParams.model_validate(job.params),
                approved_plan=job.plan if approved else None,
            ),
            JobStatus.RUNNING,
        )


def _extract_partial_progress(
    state: Mapping[str, Any] | None,
) -> tuple[float, dict[str, Any] | None]:
    if not state:
        return 0.0, None
    cost_obj = state.get("cost")
    total_usd = float(getattr(cost_obj, "total_usd", 0.0) or 0.0)
    plan_obj = state.get("plan")
    plan_data: dict[str, Any] | None = None
    if plan_obj is not None:
        plan_data = (
            plan_obj.model_dump(mode="json") if hasattr(plan_obj, "model_dump") else dict(plan_obj)
        )
    return total_usd, plan_data


async def store_result(
    db: Database,
    job_id: uuid.UUID,
    result: RunnerResult,
    *,
    publisher: EventPublisher | None = None,
) -> uuid.UUID:
    completed_payload: dict[str, Any] = {
        "total_cost_usd": result.cost_usd,
        "ts": time.time(),
    }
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
            inaccessible_sources=list(result.inaccessible_sources),
            partial=result.partial,
        )
        report.sources = [ReportSource(source=source, n=n) for n, source in linked]
        session.add(report)
        await session.flush()

        job.status = JobStatus.COMPLETED.value
        job.finished_at = utcnow()
        job.cost_usd = Decimal(str(round(result.cost_usd, 4)))
        if result.plan is not None:
            job.plan = result.plan
        completed_payload["report_id"] = str(report.id)
        event_row = JobEvent(
            job_id=job.id,
            type="completed",
            payload=completed_payload,
        )
        session.add(event_row)
        await session.flush()
        event_id = int(event_row.id)
        report_id = report.id

    if publisher is not None:
        await publisher.publish(
            job_id, event_id=event_id, event_type="completed", payload=completed_payload
        )
    return report_id


async def store_failure(
    db: Database,
    job_id: uuid.UUID,
    code: str,
    message: str,
    *,
    publisher: EventPublisher | None = None,
) -> None:
    message = message[:ERROR_MESSAGE_MAX]
    failed_payload: dict[str, Any] = {
        "error_code": code,
        "message": message,
        "ts": time.time(),
    }
    async with db.session() as session:
        job = await session.get(ResearchJob, job_id, with_for_update=True)
        if job is None or JobStatus(job.status).is_terminal:
            return
        job.status = JobStatus.FAILED.value
        job.finished_at = utcnow()
        job.error = {"code": code, "message": message}
        event_row = JobEvent(
            job_id=job.id,
            type="failed",
            payload=failed_payload,
        )
        session.add(event_row)
        await session.flush()
        event_id = int(event_row.id)

    if publisher is not None:
        await publisher.publish(
            job_id, event_id=event_id, event_type="failed", payload=failed_payload
        )


async def store_cancelled(
    db: Database,
    job_id: uuid.UUID,
    *,
    cost_usd: float = 0.0,
    plan: dict[str, Any] | None = None,
    publisher: EventPublisher | None = None,
) -> None:
    cancelled_payload: dict[str, Any] = {"cost_usd": cost_usd, "ts": time.time()}
    async with db.session() as session:
        job = await session.get(ResearchJob, job_id, with_for_update=True)
        if job is None:
            return
        current = JobStatus(job.status)
        if current in {JobStatus.COMPLETED, JobStatus.FAILED}:
            return
        job.status = JobStatus.CANCELLED.value
        job.finished_at = job.finished_at or utcnow()
        if cost_usd > 0:
            job.cost_usd = Decimal(str(round(cost_usd, 4)))
        if plan is not None:
            job.plan = plan
        event_row = JobEvent(
            job_id=job.id,
            type="cancelled",
            payload=cancelled_payload,
        )
        session.add(event_row)
        await session.flush()
        event_id = int(event_row.id)

    if publisher is not None:
        await publisher.publish(
            job_id, event_id=event_id, event_type="cancelled", payload=cancelled_payload
        )


async def store_awaiting_approval(
    db: Database,
    job_id: uuid.UUID,
    *,
    plan: dict[str, Any] | None,
    cost_usd: float = 0.0,
    publisher: EventPublisher | None = None,
) -> None:
    """FR-03: the graph paused after planning; the plan waits for POST /plan/approve."""
    payload: dict[str, Any] = {"plan": plan, "cost_usd": cost_usd, "ts": time.time()}
    async with db.session() as session:
        job = await session.get(ResearchJob, job_id, with_for_update=True)
        if job is None or JobStatus(job.status).is_terminal:
            return
        job.status = JobStatus.AWAITING_APPROVAL.value
        job.plan = plan
        if cost_usd > 0:
            job.cost_usd = Decimal(str(round(cost_usd, 4)))
        event_row = JobEvent(job_id=job.id, type="awaiting_approval", payload=payload)
        session.add(event_row)
        await session.flush()
        event_id = int(event_row.id)
    if publisher is not None:
        await publisher.publish(
            job_id, event_id=event_id, event_type="awaiting_approval", payload=payload
        )


def _record_metrics(status: JobStatus, depth: str, started: float, cost: float) -> None:
    try:
        metrics.JOBS_TOTAL.labels(status=status.value).inc()
        metrics.JOB_DURATION.labels(depth=depth).observe(time.monotonic() - started)
        if status is JobStatus.COMPLETED:
            metrics.JOB_COST.labels(depth=depth).observe(cost)
    except Exception:  # metrics must never break a job
        logger.warning("job_metrics_failed", exc_info=True)


async def execute_research_job(
    db: Database,
    job_id: uuid.UUID,
    runner: ResearchRunner,
    *,
    timeout_s: float,
    cancel_signal: CancelSignal | None = None,
    allow_resume: bool = False,
    publisher: EventPublisher | None = None,
    on_report_stored: Callable[[uuid.UUID], Awaitable[object]] | None = None,
) -> JobStatus | None:
    """Execute one research job end to end and persist its terminal state.

    ``on_report_stored(report_id)`` runs after a successful store (e.g. long-term memory);
    its failure is logged and never changes the job's outcome.

    Never raises: timeouts, cancellations, budget stops and runner errors are
    recorded on ``research_jobs`` and emitted to ``job_events`` / Redis Pub/Sub.
    """
    if cancel_signal is not None and await cancel_signal.is_cancelled(str(job_id)):
        await store_cancelled(db, job_id, publisher=publisher)
        logger.info("job_cancelled_before_start", job_id=str(job_id))
        return JobStatus.CANCELLED

    job_input, current_status = await acquire_job(db, job_id, allow_resume=allow_resume)
    if job_input is None:
        logger.info(
            "job_skipped",
            job_id=str(job_id),
            status=current_status.value if current_status else "missing",
        )
        return current_status

    depth = job_input.params.depth.value
    with telemetry.job_trace(
        job_id=job_input.job_id,
        user_id=job_input.user_id,
        question=job_input.question,
        depth=depth,
        record_metrics=False,  # _record_metrics below already writes the job metrics
    ) as trace:
        started = time.monotonic()
        logger.info("job_started", depth=depth)
        metrics.JOBS_RUNNING.inc()
        try:
            try:
                result = await asyncio.wait_for(
                    runner(job_input, make_event_sink(db, job_id, publisher=publisher)),
                    timeout=timeout_s,
                )
            except PlanApprovalRequiredError as exc:
                cost, plan = _extract_partial_progress(exc.state)
                await store_awaiting_approval(
                    db, job_id, plan=plan, cost_usd=cost, publisher=publisher
                )
                trace.update(metadata={"status": "awaiting_approval", "cost_usd": cost})
                logger.info("job_awaiting_approval", cost_usd=cost)
                return JobStatus.AWAITING_APPROVAL
            except JobCancelledError as exc:
                partial_cost, partial_plan = _extract_partial_progress(exc.state)
                await store_cancelled(
                    db, job_id, cost_usd=partial_cost, plan=partial_plan, publisher=publisher
                )
                _record_metrics(JobStatus.CANCELLED, depth, started, partial_cost)
                trace.update(metadata={"status": "cancelled", "cost_usd": partial_cost})
                logger.info("job_cancelled", cost_usd=partial_cost)
                return JobStatus.CANCELLED
            except TimeoutError:
                logger.warning("job_failed", error_code="TIMEOUT")
                await store_failure(
                    db, job_id, "TIMEOUT", f"Job exceeded {timeout_s:g}s", publisher=publisher
                )
                _record_metrics(JobStatus.FAILED, depth, started, 0.0)
                trace.update(metadata={"status": "failed", "error_code": "TIMEOUT"})
                return JobStatus.FAILED
            except Exception as exc:
                code = (
                    "BUDGET_EXCEEDED"
                    if type(exc).__name__ == "BudgetExceededError"
                    else "RUNNER_ERROR"
                )
                logger.error("job_failed", error_code=code, exc_info=True)
                await store_failure(
                    db, job_id, code, f"{type(exc).__name__}: {exc}", publisher=publisher
                )
                _record_metrics(JobStatus.FAILED, depth, started, 0.0)
                trace.update(metadata={"status": "failed", "error_code": code})
                return JobStatus.FAILED

            try:
                report_id = await store_result(db, job_id, result, publisher=publisher)
            except Exception as exc:
                logger.error("job_failed", error_code="PERSISTENCE_ERROR", exc_info=True)
                await store_failure(
                    db, job_id, "PERSISTENCE_ERROR", type(exc).__name__, publisher=publisher
                )
                _record_metrics(JobStatus.FAILED, depth, started, 0.0)
                trace.update(metadata={"status": "failed", "error_code": "PERSISTENCE_ERROR"})
                return JobStatus.FAILED

            if on_report_stored is not None:
                try:
                    await on_report_stored(report_id)
                except Exception:
                    logger.warning("on_report_stored_failed", exc_info=True)
            _record_metrics(JobStatus.COMPLETED, depth, started, result.cost_usd)
            trace.update(
                output={
                    "report_id": str(report_id),
                    "sources": len(result.sources),
                    "partial": result.partial,
                },
                metadata={"status": "completed", "cost_usd": result.cost_usd},
            )
            logger.info("job_completed", report_id=str(report_id), cost_usd=result.cost_usd)
            return JobStatus.COMPLETED
        finally:
            metrics.JOBS_RUNNING.dec()
