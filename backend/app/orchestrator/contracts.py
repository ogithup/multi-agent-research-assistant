"""Pydantic contracts shared by all agents (frozen at end of Sprint 1, Tuesday).

Changes require a `contract-change` PR with two approvals (Oguz + Muhammed).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Depth(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class SourceType(StrEnum):
    WEB = "web"
    ARXIV = "arxiv"
    SEMANTIC_SCHOLAR = "semantic_scholar"
    UPLOAD = "upload"


class ResearchParams(_Contract):
    depth: Depth = Depth.STANDARD
    max_budget_usd: float = Field(default=1.0, gt=0)
    source_types: list[SourceType] = Field(
        default_factory=lambda: [SourceType.WEB, SourceType.ARXIV, SourceType.SEMANTIC_SCHOLAR]
    )
    lang: str = "tr"
    max_critic_rounds: int = Field(default=2, ge=0, le=5)
    approve_plan: bool = False


class SubQuestion(_Contract):
    id: str
    text: str
    queries: list[str] = Field(min_length=1)
    source_types: list[SourceType] = Field(default_factory=list)


class ResearchPlan(_Contract):
    sub_questions: list[SubQuestion] = Field(min_length=1, max_length=8)
    rationale: str = ""


class SourceCandidate(_Contract):
    url: str
    title: str
    snippet: str = ""
    sub_question_id: str
    source_type: SourceType = SourceType.WEB
    doi: str | None = None
    score: float = 0.0


class Source(_Contract):
    id: str
    url: str
    title: str
    source_type: SourceType = SourceType.WEB
    doi: str | None = None
    content: str = ""
    accessible: bool = True
    error: str | None = None
    fetched_at: datetime | None = None


class Evidence(_Contract):
    id: str
    source_id: str
    sub_question_id: str
    quote: str
    location: str = ""  # page / section
    claim: str = ""
    score: float = Field(default=0.0, ge=0.0, le=1.0)


class ComparisonTable(_Contract):
    columns: list[str]
    rows: list[list[str]]
    row_citations: list[list[str]] = Field(default_factory=list)  # evidence ids per row
    # evidence ids per cell, same shape as rows; empty when only row_citations is known
    cell_citations: list[list[list[str]]] = Field(default_factory=list)


class Finding(_Contract):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class Contradiction(_Contract):
    topic: str
    evidence_ids: list[str] = Field(default_factory=list)
    note: str = ""


class Analysis(_Contract):
    table: ComparisonTable | None = None
    findings: list[Finding] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)


class CritiqueVerdict(StrEnum):
    APPROVE = "approve"
    NEED_EVIDENCE = "need_evidence"
    REANALYZE = "reanalyze"


class Critique(_Contract):
    round: int
    verdict: CritiqueVerdict
    gaps: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    followup_queries: list[str] = Field(default_factory=list)


class Citation(_Contract):
    n: int
    source_id: str
    evidence_id: str | None = None


class Report(_Contract):
    markdown: str
    summary: str = ""
    citations: list[Citation] = Field(default_factory=list)
    inaccessible_sources: list[str] = Field(default_factory=list)
    partial: bool = False


class CostEntry(_Contract):
    role: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class CostLedger(_Contract):
    entries: list[CostEntry] = Field(default_factory=list)
    total_usd: float = 0.0
    total_tokens: int = 0

    def add(self, entry: CostEntry) -> CostLedger:
        """Return a new ledger including `entry` (immutable update for graph state)."""
        return CostLedger(
            entries=[*self.entries, entry],
            total_usd=self.total_usd + entry.cost_usd,
            total_tokens=self.total_tokens + entry.input_tokens + entry.output_tokens,
        )


class AgentError(_Contract):
    agent: str
    message: str
    recoverable: bool = True
    ref: str | None = None


# --- SSE event contract (docs section 8.3) ---------------------------------

SSEEventType = Literal[
    "agent_started",
    "source_found",
    "agent_finished",
    "critique",
    "report_delta",
    "completed",
    "failed",
]


class AgentEvent(_Contract):
    type: SSEEventType
    data: dict[str, object] = Field(default_factory=dict)
