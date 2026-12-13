"""Research job CRUD, response mapping and cancellation (S1-MU-3, S2-MU-1, S2-MU-3)."""

from __future__ import annotations

import time
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

import structlog
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import AppError, ConflictError, NotFoundError, QuotaExceededError
from app.db.base import utcnow
from app.db.session import Database
from app.models import JobEvent, JobStatus, ResearchJob, User
from app.orchestrator.contracts import ResearchParams, ResearchPlan
from app.orchestrator.events import RedisCancelSignal
from app.schemas.research import JobError, ResearchCreate, ResearchJobRead
from app.services import job_service
from app.services.runner import ResearchRunner
from app.workers.publisher import RedisEventPublisher

logger = structlog.get_logger(__name__)


QUOTA_WINDOW = timedelta(hours=24)
_OPEN = (JobStatus.QUEUED.value, JobStatus.RUNNING.value, JobStatus.AWAITING_APPROVAL.value)


async def check_quota(
    session: AsyncSession, user: User, *, requested_budget_usd: float, daily_usd: float
) -> None:
    """FR-18: at most ``users.quota`` jobs and ``daily_usd`` dollars per rolling 24 hours.

    A job that has not finished counts with its full requested budget (it may still spend
    it); a finished one with what it actually cost. Deleted reports still count.
    """
    since = utcnow() - QUOTA_WINDOW
    row = (
        await session.execute(
            select(
                func.count(ResearchJob.id),
                func.coalesce(func.sum(ResearchJob.cost_usd), 0),
            ).where(ResearchJob.user_id == user.id, ResearchJob.created_at >= since)
        )
    ).one()
    jobs_used, spent = int(row[0]), float(row[1] or Decimal("0"))
    open_jobs = (
        await session.scalars(
            select(ResearchJob).where(
                ResearchJob.user_id == user.id,
                ResearchJob.created_at >= since,
                ResearchJob.status.in_(_OPEN),
            )
        )
    ).all()
    # Reserve the rest of each open job's budget on top of what it already spent.
    reserved = sum(
        max(0.0, float(j.params.get("max_budget_usd", 0.0)) - float(j.cost_usd)) for j in open_jobs
    )
    reset_at = (utcnow() + QUOTA_WINDOW).isoformat()
    if jobs_used >= user.quota:
        raise QuotaExceededError(
            f"Daily research limit reached ({user.quota} jobs per 24 h)",
            details={"limit_jobs": user.quota, "used_jobs": jobs_used, "window_hours": 24},
        )
    committed = spent + reserved
    if committed + requested_budget_usd > daily_usd + 1e-9:
        raise QuotaExceededError(
            f"Daily budget of ${daily_usd:g} would be exceeded",
            details={
                "limit_usd": daily_usd,
                "committed_usd": round(committed, 4),
                "requested_usd": requested_budget_usd,
                "window_hours": 24,
                "retry_after_hint": reset_at,
            },
        )


async def create_job(session: AsyncSession, user: User, body: ResearchCreate) -> ResearchJob:
    job = ResearchJob(
        user_id=user.id,
        question=body.question,
        params=body.to_params().model_dump(mode="json"),
        status=JobStatus.QUEUED.value,
    )
    session.add(job)
    # Commit now: the ARQ worker opens its own session and must see the row.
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


async def cancel_job(
    session: AsyncSession,
    user: User,
    job_id: uuid.UUID,
    *,
    redis_client: Any | None = None,
) -> ResearchJob:
    """Request cancellation of a queued or running research job (FR-16)."""
    job = await session.scalar(
        select(ResearchJob)
        .options(selectinload(ResearchJob.report))
        .where(
            ResearchJob.id == job_id,
            ResearchJob.user_id == user.id,
            ResearchJob.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if job is None:
        raise NotFoundError("Research job not found", details={"job_id": str(job_id)})

    current = JobStatus(job.status)
    if current is JobStatus.CANCELLED:
        return job
    if current in {JobStatus.COMPLETED, JobStatus.FAILED}:
        raise ConflictError(
            f"Cannot cancel job in '{current.value}' state",
            details={"job_id": str(job_id), "status": current.value},
        )

    if redis_client is not None:
        try:
            await RedisCancelSignal(redis_client).request(str(job.id))
        except Exception:
            logger.warning("cancel_signal_set_failed", job_id=str(job.id), exc_info=True)

    # No worker holds a queued or paused job: cancel it right here.
    if current in {JobStatus.QUEUED, JobStatus.AWAITING_APPROVAL}:
        cancelled_payload: dict[str, Any] = {
            "cost_usd": float(job.cost_usd),
            "ts": time.time(),
        }
        job.status = JobStatus.CANCELLED.value
        job.finished_at = utcnow()
        event_row = JobEvent(
            job_id=job.id,
            type="cancelled",
            payload=cancelled_payload,
        )
        session.add(event_row)
        await session.flush()
        if redis_client is not None:
            await RedisEventPublisher(redis_client).publish(
                job.id,
                event_id=int(event_row.id),
                event_type="cancelled",
                payload=cancelled_payload,
            )

    return job


async def approve_plan(
    session: AsyncSession, user: User, job_id: uuid.UUID, plan: dict[str, Any]
) -> ResearchJob:
    """FR-03: store the (edited) plan and queue the paused job again."""
    job = await session.scalar(
        select(ResearchJob)
        .options(selectinload(ResearchJob.report))
        .where(
            ResearchJob.id == job_id,
            ResearchJob.user_id == user.id,
            ResearchJob.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if job is None:
        raise NotFoundError("Research job not found", details={"job_id": str(job_id)})
    if JobStatus(job.status) is not JobStatus.AWAITING_APPROVAL:
        raise ConflictError(
            f"Job is not waiting for plan approval (status '{job.status}')",
            details={"job_id": str(job_id), "status": job.status},
        )
    try:
        approved = ResearchPlan.model_validate(plan)
    except ValidationError as exc:
        raise AppError(
            "Invalid plan",
            code="INVALID_PLAN",
            status_code=422,
            details={"errors": exc.errors(include_url=False)},
        ) from None
    job.plan = approved.model_dump(mode="json")
    job.status = JobStatus.QUEUED.value
    session.add(JobEvent(job_id=job.id, type="plan_approved", payload={"ts": time.time()}))
    await session.commit()  # the worker opens its own session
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


async def run_job(
    db: Database, job_id: uuid.UUID, runner: ResearchRunner, *, timeout_s: float
) -> None:
    """Backward-compatible wrapper around ``job_service.execute_research_job``."""
    await job_service.execute_research_job(db, job_id, runner, timeout_s=timeout_s)
