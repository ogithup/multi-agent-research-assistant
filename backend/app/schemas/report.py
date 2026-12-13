from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.orchestrator.contracts import Depth, SourceType
from app.schemas.common import APIModel


class SourceRead(APIModel):
    n: int = Field(ge=1, description="Citation number used as [n] in the report markdown.")
    title: str
    url: str
    id: uuid.UUID | None = None
    doi: str | None = None
    type: SourceType = SourceType.WEB


class ReportRead(APIModel):
    """GET /reports/{id}. ``id``/``question``/``markdown``/``sources`` are required by the
    frontend report page; the rest is optional detail."""

    id: uuid.UUID
    question: str
    markdown: str
    sources: list[SourceRead]
    job_id: uuid.UUID | None = None
    title: str | None = None
    summary: str | None = None
    inaccessible_sources: list[str] = Field(default_factory=list)
    partial: bool = False
    created_at: datetime | None = None


class ReportListItem(APIModel):
    id: uuid.UUID
    job_id: uuid.UUID
    title: str
    question: str
    summary: str | None = None
    created_at: datetime
    depth: Depth | None = None


class AskRequest(APIModel):
    question: str = Field(min_length=3, max_length=2000)


class AskResponse(APIModel):
    answer_markdown: str
    sources: list[SourceRead]
    cost_usd: float


class TraceStep(APIModel):
    agent: str
    started_at: datetime
    duration_ms: int
    tokens: int
    cost_usd: float
    input_preview: str | None = None
    output_preview: str | None = None


class ReportTrace(APIModel):
    report_id: uuid.UUID
    trace_id: str | None = None
    steps: list[TraceStep]


ExportFormat = Literal["pdf", "md"]
