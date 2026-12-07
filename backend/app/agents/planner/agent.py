"""Planner: split the research question into a validated ResearchPlan (FR-02)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from app.agents.base import AgentContext
from app.orchestrator.contracts import Depth, ResearchPlan, SourceType, SubQuestion
from app.orchestrator.registry import register_agent
from app.orchestrator.state import ResearchState

PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"
MEMORY_PROMPT_PATH = PROMPT_PATH.with_name("memory.md")
# ctx.settings key filled by the research memory (FR-19): [{"question": ..., "summary": ...}]
MEMORY_KEY = "related_reports"
MAX_MEMORIES = 3
MAX_MEMORY_CHARS = 600
MIN_SUB_QUESTIONS = 3
MAX_SUB_QUESTIONS = 8
MAX_QUERIES = 3
# Requested range per depth; the contract limit is always 3-8.
_RANGE = {Depth.QUICK: (3, 4), Depth.STANDARD: (4, 6), Depth.DEEP: (6, 8)}


class _PlannedQuestion(BaseModel):
    text: str = Field(min_length=1)
    queries: list[str] = Field(min_length=1)
    # Plain strings: an unknown source name must not fail the whole plan.
    source_types: list[str] = Field(default_factory=list)


class _PlanDraft(BaseModel):
    sub_questions: list[_PlannedQuestion] = Field(min_length=MIN_SUB_QUESTIONS)
    rationale: str = ""


def _clean(values: list[str]) -> list[str]:
    """Collapse whitespace, drop blanks and case-insensitive duplicates."""
    unique: dict[str, str] = {}
    for value in values:
        text = " ".join(value.split())
        if text:
            unique.setdefault(text.casefold(), text)
    return list(unique.values())


def _memories(related: Any) -> list[dict[str, str]]:
    """The most similar previous reports, trimmed; malformed entries are ignored."""
    found = []
    for item in related if isinstance(related, list) else []:
        if not isinstance(item, dict):
            continue
        entry = {
            key: " ".join(str(item.get(key) or "").split())[:MAX_MEMORY_CHARS]
            for key in ("question", "summary")
        }
        if any(entry.values()):
            found.append(entry)
    return found[:MAX_MEMORIES]


def _build_plan(draft: _PlanDraft, allowed: list[SourceType], limit: int) -> ResearchPlan:
    sub_questions: list[SubQuestion] = []
    seen: set[str] = set()
    for item in draft.sub_questions:
        text = " ".join(item.text.split())
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        sub_questions.append(
            SubQuestion(
                id=f"q{len(sub_questions) + 1}",
                text=text,
                queries=_clean(item.queries)[:MAX_QUERIES] or [text],
                # Empty means "every source type the user selected".
                source_types=[s for s in allowed if s.value in item.source_types],
            )
        )
        if len(sub_questions) == limit:
            break
    if len(sub_questions) < MIN_SUB_QUESTIONS:
        raise ValueError(f"planner returned fewer than {MIN_SUB_QUESTIONS} distinct sub-questions")
    return ResearchPlan(sub_questions=sub_questions, rationale=draft.rationale.strip())


@register_agent("planner")
class PlannerAgent:
    name: ClassVar[str] = "planner"

    async def run(self, state: ResearchState, ctx: AgentContext) -> dict[str, Any]:
        params = state["params"]
        low, high = _RANGE[params.depth]
        allowed: list[SourceType] = [s for s in params.source_types if s != SourceType.UPLOAD]
        system = PROMPT_PATH.read_text(encoding="utf-8")
        request: dict[str, Any] = {
            "question": state["question"],
            "report_language": params.lang,
            "sub_question_count": f"{low}-{high}",
            "allowed_source_types": [s.value for s in allowed],
        }
        if memories := _memories(ctx.settings.get(MEMORY_KEY)):
            # Added only when there is history, so runs without memory are unchanged.
            system = f"{system}\n{MEMORY_PROMPT_PATH.read_text(encoding='utf-8')}"
            request["previous_research"] = memories
        draft = await ctx.llm.complete(
            role=self.name,
            system=system,
            prompt=json.dumps(request, ensure_ascii=False),
            schema=_PlanDraft,
            cache_system=True,
        )
        return {"plan": _build_plan(draft, allowed, high)}
