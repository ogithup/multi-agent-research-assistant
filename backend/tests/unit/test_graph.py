import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from app.agents.base import AgentContext
from app.llm import FakeLLM
from app.llm.gateway import BudgetExceededError
from app.orchestrator import registry
from app.orchestrator.contracts import (
    AgentEvent,
    Analysis,
    Report,
    ResearchParams,
    SourceType,
)
from app.orchestrator.graph import GraphConfig, ResearchJob, run_research

PLAN = {
    "sub_questions": [
        {"text": f"EdgeFace topic {name}", "queries": [name, "x", "y"]}
        for name in ("alpha", "beta", "gamma", "delta")
    ]
}


class Tool:
    def __init__(self, fn: Callable[..., Any]) -> None:
        self.fn = fn

    async def run(self, **kw: Any) -> Any:
        result = self.fn(**kw)
        return await result if asyncio.iscoroutine(result) else result


class Tools:
    def __init__(self, **tools: Any) -> None:
        self.tools = tools

    def get(self, name: str) -> Any:
        return self.tools[name]


def _search(query: str, max_results: int) -> list[dict[str, Any]]:
    if query in ("x", "y"):
        return []
    return [{"url": f"https://{query}.org/p", "title": query, "snippet": "s", "score": 0.9}]


def _fetch(url: str) -> dict[str, str]:
    return {"text": f"EdgeFace topic results from {url}."}


def _ctx(
    events: list[AgentEvent],
    *,
    search: Callable[..., Any] = _search,
    fetch: Callable[..., Any] = _fetch,
    **responses: Any,
) -> AgentContext:
    async def emit(e: AgentEvent) -> None:
        events.append(e)

    return AgentContext(
        llm=FakeLLM({"planner": PLAN, "writer": "Rapor [1] [2]", **responses}),
        tools=Tools(web_search=Tool(search), fetch=Tool(fetch)),
        emit=emit,
    )


async def _run(ctx: AgentContext, config: GraphConfig | None = None) -> Any:
    job = ResearchJob("j1", "u1", "EdgeFace?", ResearchParams(source_types=[SourceType.WEB]))
    return await run_research(job, ctx, config=config)


async def test_pipeline_produces_plan_evidence_and_sourced_report() -> None:
    events: list[AgentEvent] = []
    final = await _run(_ctx(events))
    assert len(final["plan"].sub_questions) == 4 and len(final["sources"]) == 4
    assert {e.sub_question_id for e in final["evidence"]} == {"q1", "q2", "q3", "q4"}
    assert "[1]" in final["report"].markdown and final["errors"] == []
    started = [e.data["agent"] for e in events if e.type == "agent_started"]
    assert started == [
        "planner",
        "searcher",
        "searcher",
        "searcher",
        "searcher",
        "reader",
        "analyst",  # registered, runs between Reader and Writer
        "writer",
    ]
    # Without an analyst fixture the agent degrades to an "unknown" instead of failing the job.
    assert final["analysis"] is not None and final["analysis"].unknowns
    assert [e.type for e in events].count("source_found") == 4
    assert events[-1].type == "completed" and all("ts" in e.data for e in events)


async def test_planner_finished_event_carries_the_plan() -> None:
    events: list[AgentEvent] = []
    final = await _run(_ctx(events))
    finished = next(
        e for e in events if e.type == "agent_finished" and e.data["agent"] == "planner"
    )
    planned = final["plan"].sub_questions
    assert [q["id"] for q in finished.data["sub_questions"]] == [q.id for q in planned]
    first = finished.data["sub_questions"][0]
    assert first["question"] == planned[0].text and first["queries"] == planned[0].queries
    assert first["source_types"] == [t.value for t in planned[0].source_types]
    others = [e for e in events if e.type == "agent_finished" and e.data["agent"] != "planner"]
    assert all("sub_questions" not in e.data for e in others)


@pytest.mark.parametrize("limit", [4, 2])
async def test_searchers_run_in_parallel_up_to_the_limit(limit: int) -> None:
    running = peak = 0

    async def slow(query: str, max_results: int) -> list[dict[str, Any]]:
        nonlocal running, peak
        if query in ("x", "y"):
            return []
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        return _search(query, max_results)

    await _run(_ctx([], search=slow), GraphConfig(max_parallel_searchers=limit))
    assert peak == limit


async def test_slow_searcher_times_out_without_failing_the_job() -> None:
    async def search(query: str, max_results: int) -> list[dict[str, Any]]:
        if query == "beta":
            await asyncio.sleep(5)
        return _search(query, max_results)

    final = await _run(_ctx([], search=search), GraphConfig(searcher_timeout=0.2))
    assert len(final["sources"]) == 3
    assert [(e.agent, e.ref) for e in final["errors"]] == [("searcher", "q2")]


async def test_unreachable_source_is_listed_not_fatal() -> None:
    def fetch(url: str) -> Any:
        if "beta" in url:
            raise ValueError("paywall")
        return _fetch(url)

    final = await _run(_ctx([], fetch=fetch))
    assert final["report"].inaccessible_sources == ["https://beta.org/p"]


async def test_planner_failure_falls_back_to_the_question() -> None:
    final = await _run(_ctx([], planner={"sub_questions": []}, searcher={"queries": ["alpha"]}))
    assert [q.text for q in final["plan"].sub_questions] == ["EdgeFace?"]
    assert final["errors"][0].agent == "planner" and final["report"] is not None


async def test_registered_analyst_runs_before_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    class Analyst:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            return {"analysis": Analysis(unknowns=[f"{len(state['evidence'])} evidence"])}

    class Writer:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            return {"report": Report(markdown=state["analysis"].unknowns[0])}

    monkeypatch.setitem(registry._AGENTS, "analyst", Analyst)
    monkeypatch.setitem(registry._AGENTS, "writer", Writer)
    final = await _run(_ctx([]))
    assert final["report"].markdown == "4 evidence"


async def test_fallback_writer_is_used_without_registered_writer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.orchestrator.graph.has_agent", lambda name: False)
    final = await _run(_ctx([]))
    assert "## Kaynakça" in final["report"].markdown


@pytest.mark.parametrize(
    ("role", "error"), [("writer", KeyError), ("planner", BudgetExceededError)]
)
async def test_fatal_errors_emit_failed(role: str, error: type[Exception]) -> None:
    def boom(prompt: str) -> Any:
        raise BudgetExceededError(1.0, 1.0) if error is BudgetExceededError else KeyError(role)

    events: list[AgentEvent] = []
    with pytest.raises(error):
        await _run(_ctx(events, **{role: boom}))
    assert events[-1].type == "failed" and events[-1].data["error_code"] == error.__name__
