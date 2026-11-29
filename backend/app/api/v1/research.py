"""Research job endpoints (FR-01, FR-03, FR-16).

Sprint 1 contract stubs; implemented in S1-MU-3 (create/get), S2-MU-3 (cancel)
and S3-MU-3 (plan approval).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, status

from app.api.deps import ERROR_RESPONSES, NOT_IMPLEMENTED_RESPONSE
from app.core.errors import NotImplementedYetError
from app.schemas.research import (
    PlanApproveRequest,
    ResearchCreate,
    ResearchCreated,
    ResearchJobRead,
)

router = APIRouter(prefix="/research", tags=["research"])


@router.post(
    "",
    response_model=ResearchCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a research job",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def create_research(body: ResearchCreate) -> ResearchCreated:
    raise NotImplementedYetError("Ships in S1-MU-3")


@router.get(
    "/{id}",
    response_model=ResearchJobRead,
    summary="Job status, plan, progress and cost",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def get_research(id: uuid.UUID) -> ResearchJobRead:
    raise NotImplementedYetError("Ships in S1-MU-3")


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
