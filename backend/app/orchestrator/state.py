"""Shared graph state. Owner: Oguz — changes need PR + 2 approvals."""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from app.orchestrator.contracts import (
    AgentError,
    Analysis,
    CostLedger,
    Critique,
    Evidence,
    Report,
    ResearchParams,
    ResearchPlan,
    Source,
    SourceCandidate,
)


class ResearchState(TypedDict):
    job_id: str
    user_id: str
    question: str
    params: ResearchParams
    plan: ResearchPlan | None  # Planner writes
    candidates: Annotated[list[SourceCandidate], operator.add]  # Searchers append in parallel
    sources: list[Source]  # Reader writes (deduplicated, content read)
    evidence: Annotated[list[Evidence], operator.add]
    analysis: Analysis | None  # Analyst writes
    critique: Critique | None  # Critic writes
    critic_rounds: int
    report: Report | None  # Writer writes
    cost: CostLedger  # LLM gateway updates
    errors: Annotated[list[AgentError], operator.add]


def initial_state(
    *, job_id: str, user_id: str, question: str, params: ResearchParams | None = None
) -> ResearchState:
    return ResearchState(
        job_id=job_id,
        user_id=user_id,
        question=question,
        params=params or ResearchParams(),
        plan=None,
        candidates=[],
        sources=[],
        evidence=[],
        analysis=None,
        critique=None,
        critic_rounds=0,
        report=None,
        cost=CostLedger(),
        errors=[],
    )
