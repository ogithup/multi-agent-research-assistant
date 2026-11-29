"""SSE event payloads (Doküman 1, §8.3).

These are part of the frozen v1 contract and are published in the OpenAPI
document under ``components.schemas`` so the frontend can generate types.
Each SSE message is ``event: <type>`` + ``data: <JSON payload>``; ``id`` is the
``job_events.id`` sequence and is used for ``Last-Event-ID`` replay.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

AgentName = Literal["planner", "searcher", "reader", "analyst", "critic", "writer"]


class _Event(BaseModel):
    ts: float | None = None


class AgentStartedEvent(_Event):
    agent: AgentName
    sub_question_id: str | None = None


class SourceFoundEvent(_Event):
    source_id: str
    title: str | None = None
    url: str


class AgentFinishedEvent(_Event):
    agent: AgentName
    duration_ms: int
    tokens: int
    cost_usd: float


class CritiqueEvent(_Event):
    round: int
    verdict: Literal["approved", "needs_more_evidence", "needs_reanalysis"]
    gaps: list[str] = []


class ReportDeltaEvent(_Event):
    markdown: str


class CompletedEvent(_Event):
    report_id: str
    total_cost_usd: float


class FailedEvent(_Event):
    error_code: str
    message: str | None = None
    partial_report_id: str | None = None


SSE_EVENT_MODELS: dict[str, type[BaseModel]] = {
    "agent_started": AgentStartedEvent,
    "source_found": SourceFoundEvent,
    "agent_finished": AgentFinishedEvent,
    "critique": CritiqueEvent,
    "report_delta": ReportDeltaEvent,
    "completed": CompletedEvent,
    "failed": FailedEvent,
}
