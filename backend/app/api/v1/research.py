"""Research job endpoints (FR-01, FR-03, FR-16).

Create/get are implemented (S1-MU-3); S2-MU-1 dispatches jobs to the ARQ worker
when ``app.state.arq_pool`` is configured (falling back to BackgroundTasks in
unit tests without Redis); cancel ships in S2-MU-3 and plan approval in S3-MU-3.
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
from app.core.errors import NotImplementedYetError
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
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def create_research(
    body: ResearchCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    session: DbSession,
    user: CurrentUser,
    runner: Annotated[ResearchRunner, Depends(get_runner)],
) -> ResearchCreated:
    job = await research_service.create_job(session, user, body)
    settings = request.app.state.settings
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
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def approve_plan(id: uuid.UUID, body: PlanApproveRequest) -> ResearchJobRead:
    raise NotImplementedYetError("Ships in S3-MU-3")


@router.post(
    "/{id}/cancel",
    response_model=ResearchJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Cancel a running job — FR-16",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def cancel_research(id: uuid.UUID) -> ResearchJobRead:
    raise NotImplementedYetError("Ships in S2-MU-3")
