"""HTTP schemas for research jobs.

Request parameters mirror ``app.orchestrator.contracts.ResearchParams`` (Oğuz) so the
API can hand them to the graph unchanged; ``to_params()`` does the conversion.
The body is flat (``{"question": ..., "depth": ...}``) to match the frontend client.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.models.enums import JobStatus
from app.orchestrator.contracts import Depth, ResearchParams, SourceType
from app.schemas.common import APIModel

QUESTION_MIN_LENGTH = 10
QUESTION_MAX_LENGTH = 2000
MAX_BUDGET_USD = 5.0

Language = Literal["tr", "en"]


class ResearchCreate(APIModel):
    """POST /research body (FR-01). Only ``question`` is required."""

    question: str = Field(min_length=QUESTION_MIN_LENGTH, max_length=QUESTION_MAX_LENGTH)
    depth: Depth = Depth.STANDARD
    source_types: list[SourceType] = Field(
        default_factory=lambda: [SourceType.WEB, SourceType.ARXIV, SourceType.SEMANTIC_SCHOLAR],
        min_length=1,
    )
    lang: Language = "tr"
    max_budget_usd: float = Field(default=1.0, gt=0, le=MAX_BUDGET_USD)
    max_critic_rounds: int = Field(default=2, ge=0, le=5)
    approve_plan: bool = Field(
        default=False, description="FR-03: pause after planning until the plan is approved."
    )

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        value = value.strip()
        if len(value) < QUESTION_MIN_LENGTH:
            raise ValueError(f"question must be at least {QUESTION_MIN_LENGTH} characters")
        return value

    @field_validator("source_types")
    @classmethod
    def _dedupe(cls, value: list[SourceType]) -> list[SourceType]:
        return list(dict.fromkeys(value))

    def to_params(self) -> ResearchParams:
        return ResearchParams(
            depth=self.depth,
            max_budget_usd=self.max_budget_usd,
            source_types=self.source_types,
            lang=self.lang,
            max_critic_rounds=self.max_critic_rounds,
            approve_plan=self.approve_plan,
        )


class ResearchCreated(APIModel):
    job_id: uuid.UUID
    status: JobStatus
    created_at: datetime | None = None
    status_url: str | None = None
    events_url: str | None = None


class JobError(APIModel):
    code: str
    message: str


class ResearchJobRead(APIModel):
    """GET /research/{id}. ``job_id``/``status``/``report_id``/``cost_usd`` are what the
    frontend polls; the rest is detail for the live page (Sprint 2)."""

    job_id: uuid.UUID
    status: JobStatus
    report_id: uuid.UUID | None = None
    cost_usd: float = 0.0
    question: str | None = None
    params: ResearchParams | None = None
    plan: dict[str, Any] | None = None
    error: JobError | None = None
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class PlanApproveRequest(APIModel):
    """FR-03: the (optionally edited) plan the user approves."""

    plan: dict[str, Any]
