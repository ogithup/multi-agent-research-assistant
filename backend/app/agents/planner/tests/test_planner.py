import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.agents.base import AgentContext
from app.agents.planner.agent import MAX_QUERIES
from app.llm import FakeLLM
from app.orchestrator.contracts import Depth, ResearchParams, ResearchPlan, SourceType
from app.orchestrator.registry import get_agent
from app.orchestrator.state import initial_state

QUESTION = "EdgeFace ve GhostFaceNet'i LFW, boyut ve gecikme açısından karşılaştır."


def _question(text: str, **extra: Any) -> dict[str, Any]:
    return {"text": text, "queries": [f"{text} query"], **extra}


async def _plan(items: list[dict[str, Any]], params: ResearchParams | None = None) -> Any:
    llm = FakeLLM({"planner": {"sub_questions": items, "rationale": " r "}})
    state = initial_state(job_id="j", user_id="u", question=QUESTION, params=params)
    update = await get_agent("planner").run(state, AgentContext(llm=llm))
    return update, llm


async def test_plan_matches_contract_and_has_stable_ids() -> None:
    update, llm = await _plan([_question(f"konu {i}") for i in range(4)])
    plan = update["plan"]
    assert isinstance(plan, ResearchPlan) and set(update) == {"plan"}
    assert [q.id for q in plan.sub_questions] == ["q1", "q2", "q3", "q4"]
    assert all(q.queries for q in plan.sub_questions) and plan.rationale == "r"
    sent = json.loads(llm.calls[0]["prompt"])
    assert sent["question"] == QUESTION and sent["sub_question_count"] == "4-6"
    assert llm.calls[0]["role"] == "planner"


async def test_queries_are_cleaned_capped_and_never_empty() -> None:
    items = [
        {"text": "a", "queries": ["  x   y ", "X Y", "z", "w", "v"]},
        {"text": "b", "queries": ["   "]},
        _question("c"),
    ]
    update, _ = await _plan(items)
    first, second, _third = update["plan"].sub_questions
    assert first.queries == ["x y", "z", "w"]
    assert second.queries == ["b"]


async def test_source_types_are_limited_to_the_users_selection() -> None:
    params = ResearchParams(source_types=[SourceType.ARXIV, SourceType.UPLOAD])
    items = [_question(t, source_types=["web", "arxiv", "nope"]) for t in "abc"]
    update, llm = await _plan(items, params)
    assert update["plan"].sub_questions[0].source_types == [SourceType.ARXIV]
    assert json.loads(llm.calls[0]["prompt"])["allowed_source_types"] == ["arxiv"]


@pytest.mark.parametrize(("depth", "limit"), [(Depth.QUICK, 4), (Depth.DEEP, 8)])
async def test_depth_caps_sub_question_count(depth: Depth, limit: int) -> None:
    update, _ = await _plan([_question(f"k{i}") for i in range(12)], ResearchParams(depth=depth))
    assert len(update["plan"].sub_questions) == limit


async def test_too_few_sub_questions_is_rejected() -> None:
    with pytest.raises(ValidationError):
        await _plan([_question("only"), _question("two")])
    with pytest.raises(ValueError, match="fewer than 3"):
        await _plan([_question("same"), _question("SAME"), _question("same ")])


async def test_previous_research_is_passed_as_trimmed_data() -> None:
    llm = FakeLLM({"planner": {"sub_questions": [_question(f"konu {i}") for i in range(3)]}})
    related = [
        {"question": "eski soru", "summary": "uzun  özet " * 200},
        "bozuk kayıt",
        {"question": "", "summary": None},
        *({"question": f"soru {i}", "summary": "s"} for i in range(5)),
    ]
    ctx = AgentContext(llm=llm, settings={"related_reports": related})
    await get_agent("planner").run(initial_state(job_id="j", user_id="u", question=QUESTION), ctx)
    sent = json.loads(llm.calls[0]["prompt"])["previous_research"]
    assert [m["question"] for m in sent] == ["eski soru", "soru 0", "soru 1"]
    assert len(sent[0]["summary"]) == 600
    assert "previous_research" in llm.calls[0]["system"]


async def test_no_memory_leaves_the_request_unchanged() -> None:
    _, llm = await _plan([_question(f"konu {i}") for i in range(3)])
    assert "previous_research" not in llm.calls[0]["prompt"] + llm.calls[0]["system"]


async def test_prompt_asks_for_as_many_queries_as_the_searcher_runs() -> None:
    # Fewer planned queries make the Searcher spend one LLM call per sub-question.
    _, llm = await _plan([_question(f"konu {i}") for i in range(3)])
    assert f"TAM {MAX_QUERIES} adet" in llm.calls[0]["system"]
