from typing import Any

import pytest

from app.agents.base import AgentContext
from app.llm import FakeLLM
from app.orchestrator import registry
from app.orchestrator.contracts import AgentEvent, Report
from app.orchestrator.graph import ResearchJob, run_research


class FakeTool:
    def __init__(self, fn: Any) -> None:
        self.fn = fn

    async def run(self, **kw: Any) -> Any:
        return self.fn(**kw)


class Tools:
    def __init__(self, **tools: Any) -> None:
        self.tools = tools

    def get(self, name: str) -> Any:
        return self.tools[name]


def _ctx(events: list[AgentEvent], fetch: Any = None) -> AgentContext:
    async def emit(e: AgentEvent) -> None:
        events.append(e)

    def search(query: str, max_results: int) -> list[dict[str, str]]:
        return [
            {"url": "https://a.org/1", "title": "A", "snippet": "sa"},
            {"url": "https://a.org/1", "title": "dup", "snippet": ""},
            {"url": "https://b.org/2", "title": "B", "snippet": "sb"},
        ]

    fetch = fetch or (lambda url: {"text": f"content of {url}"})
    return AgentContext(
        llm=FakeLLM({"writer": "Rapor [1] [2]"}),
        tools=Tools(web_search=FakeTool(search), fetch=FakeTool(fetch)),
        emit=emit,
    )


async def test_mvp_graph_produces_sourced_report() -> None:
    events: list[AgentEvent] = []
    final = await run_research(ResearchJob("j1", "u1", "EdgeFace vs GhostFaceNet"), _ctx(events))
    report = final["report"]
    assert report is not None and "[1]" in report.markdown and "## Kaynakça" in report.markdown
    assert len(final["sources"]) == 2  # deduplicated
    assert [c.n for c in report.citations] == [1, 2]
    types = [e.type for e in events]
    assert types[0] == "agent_started" and types[-1] == "completed"
    assert types.count("source_found") == 2


async def test_unreachable_source_does_not_fail_job() -> None:
    def fetch(url: str) -> Any:
        if "b.org" in url:
            raise RuntimeError("paywall")
        return {"text": "ok"}

    events: list[AgentEvent] = []
    final = await run_research(ResearchJob("j", "u", "q"), _ctx(events, fetch))
    report = final["report"]
    assert report is not None
    assert report.inaccessible_sources == ["https://b.org/2"]
    assert len(final["errors"]) == 1 and final["errors"][0].agent == "reader"


async def test_registered_writer_is_used_over_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    class W:
        async def run(self, state, ctx):  # type: ignore[no-untyped-def]
            return {"report": Report(markdown="from registry")}

    monkeypatch.setitem(registry._AGENTS, "writer", W)
    final = await run_research(ResearchJob("j", "u", "q"), _ctx([]))
    assert final["report"] is not None and final["report"].markdown == "from registry"


async def test_fallback_writer_is_used_without_registered_writer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.orchestrator.graph.has_agent", lambda name: False)
    final = await run_research(ResearchJob("j", "u", "q"), _ctx([]))
    assert final["report"] is not None and "## Kaynakça" in final["report"].markdown


async def test_failure_emits_failed_event() -> None:
    events: list[AgentEvent] = []
    ctx = _ctx(events)
    ctx.llm = FakeLLM({})  # no writer fixture -> KeyError
    with pytest.raises(KeyError):
        await run_research(ResearchJob("j", "u", "q"), ctx)
    assert events[-1].type == "failed"
