"""Research job CRUD, response mapping and cancellation (S1-MU-3, S2-MU-1, S2-MU-3)."""

from __future__ import annotations

import time
import uuid
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import ConflictError, NotFoundError
from app.db.base import utcnow
from app.db.session import Database
from app.models import JobEvent, JobStatus, ResearchJob, User
from app.orchestrator.contracts import ResearchParams
from app.orchestrator.events import RedisCancelSignal
from app.schemas.research import JobError, ResearchCreate, ResearchJobRead
from app.services import job_service
from app.services.runner import ResearchRunner
from app.workers.publisher import RedisEventPublisher

logger = structlog.get_logger(__name__)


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

    if current is JobStatus.QUEUED:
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
