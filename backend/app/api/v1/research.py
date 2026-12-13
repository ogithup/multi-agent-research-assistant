"""Research job endpoints (FR-01, FR-03, FR-16).

Create/get shipped in S1-MU-3, ARQ dispatch in S2-MU-1, cancel in S2-MU-3;
plan approval ships in S3-MU-3.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status

from app.api.deps import (
    ERROR_RESPONSES,
    NOT_IMPLEMENTED_RESPONSE,
    CurrentUser,
    DbSession,
    get_runner,
)
from app.core.errors import ErrorResponse
from app.models import JobStatus
from app.schemas.research import (
    PlanApproveRequest,
    ResearchCreate,
    ResearchCreated,
    ResearchJobRead,
)
from app.services import job_service, research_service
from app.services.runner import ResearchRunner
from app.workers.publisher import RedisEventPublisher

router = APIRouter(prefix="/research", tags=["research"])


@router.post(
    "",
    response_model=ResearchCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a research job",
    responses={
        429: {"model": ErrorResponse, "description": "Daily quota exceeded (FR-18)"},
        **ERROR_RESPONSES,
        **NOT_IMPLEMENTED_RESPONSE,
    },
)
async def create_research(
    body: ResearchCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    session: DbSession,
    user: CurrentUser,
    runner: Annotated[ResearchRunner, Depends(get_runner)],
) -> ResearchCreated:
    settings = request.app.state.settings
    await research_service.check_quota(
        session,
        user,
        requested_budget_usd=body.max_budget_usd,
        daily_usd=settings.DAILY_USER_QUOTA_USD,
    )
    job = await research_service.create_job(session, user, body)
    arq_pool: job_service.ArqQueue | None = getattr(request.app.state, "arq_pool", None)
    if arq_pool is not None:
        await job_service.enqueue_research_job(arq_pool, job.id)
    else:
        redis_client = getattr(request.app.state, "redis", None)
        publisher = RedisEventPublisher(redis_client) if redis_client is not None else None
        background_tasks.add_task(
            job_service.execute_research_job,
            request.app.state.db,
            job.id,
            runner,
            timeout_s=settings.JOB_TIMEOUT_SECONDS,
            publisher=publisher,
        )
    base = f"{settings.API_V1_PREFIX}/research/{job.id}"
    return ResearchCreated(
        job_id=job.id,
        status=JobStatus.QUEUED,
        created_at=job.created_at,
        status_url=base,
        events_url=f"{base}/events",
    )


@router.get(
    "/{id}",
    response_model=ResearchJobRead,
    summary="Job status, plan, progress and cost",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def get_research(id: uuid.UUID, session: DbSession, user: CurrentUser) -> ResearchJobRead:
    job = await research_service.get_job(session, user, id)
    return research_service.to_read(job)


@router.post(
    "/{id}/plan/approve",
    response_model=ResearchJobRead,
    summary="Approve (optionally edited) plan — FR-03",
    responses={
        409: {"model": ErrorResponse, "description": "Job is not waiting for approval"},
        **ERROR_RESPONSES,
    },
)
async def approve_plan(
    id: uuid.UUID,
    body: PlanApproveRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: DbSession,
    user: CurrentUser,
    runner: Annotated[ResearchRunner, Depends(get_runner)],
) -> ResearchJobRead:
    job = await research_service.approve_plan(session, user, id, body.plan)
    arq_pool: job_service.ArqQueue | None = getattr(request.app.state, "arq_pool", None)
    if arq_pool is not None:
        await job_service.enqueue_research_job(arq_pool, job.id, attempt="approved")
    else:
        redis_client = getattr(request.app.state, "redis", None)
        publisher = RedisEventPublisher(redis_client) if redis_client is not None else None
        background_tasks.add_task(
            job_service.execute_research_job,
            request.app.state.db,
            job.id,
            runner,
            timeout_s=request.app.state.settings.JOB_TIMEOUT_SECONDS,
            publisher=publisher,
        )
    return research_service.to_read(job)


@router.post(
    "/{id}/cancel",
    response_model=ResearchJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Cancel a running job — FR-16",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def cancel_research(
    id: uuid.UUID,
    request: Request,
    session: DbSession,
    user: CurrentUser,
) -> ResearchJobRead:
    redis_client = getattr(request.app.state, "redis", None)
    job = await research_service.cancel_job(session, user, id, redis_client=redis_client)
    return research_service.to_read(job)
