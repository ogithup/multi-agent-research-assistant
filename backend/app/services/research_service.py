"""Research job CRUD and response mapping (S1-MU-3, S2-MU-1)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import NotFoundError
from app.db.session import Database
from app.models import JobStatus, ResearchJob, User
from app.orchestrator.contracts import ResearchParams
from app.schemas.research import JobError, ResearchCreate, ResearchJobRead
from app.services import job_service
from app.services.runner import ResearchRunner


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
