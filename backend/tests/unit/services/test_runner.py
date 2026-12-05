from __future__ import annotations

import pytest

from app.core.config import Settings
from app.orchestrator.contracts import (
    AgentEvent,
    Citation,
    CostLedger,
    Report,
    ResearchPlan,
    Source,
    SourceType,
    SubQuestion,
)
from app.orchestrator.state import initial_state
from app.services import fake_runner
from app.services.runner import ResearchJobInput, RunnerResult, load_runner, result_from_state


def _state_with_report(report: Report | None) -> dict[str, object]:
    state = dict(initial_state(job_id="j", user_id="u", question="EdgeFace mi?"))
    state["sources"] = [
        Source(
            id="s1",
            url="https://arxiv.org/abs/2307.01838",
            title="EdgeFace",
            source_type=SourceType.ARXIV,
        ),
        Source(id="s2", url="https://example.org/ghost", title="", doi="10.1/x"),
        Source(id="s3", url="https://example.org/paywall", title="P", accessible=False),
    ]
    state["report"] = report
    state["cost"] = CostLedger(total_usd=0.42)
    state["plan"] = ResearchPlan(sub_questions=[SubQuestion(id="q1", text="t", queries=["q"])])
    return state


def test_result_from_state_maps_citations_to_sources() -> None:
    report = Report(
        markdown="# R [1] [2]",
        citations=[Citation(n=2, source_id="s2"), Citation(n=1, source_id="s1")],
        inaccessible_sources=["https://example.org/paywall"],
    )
    result = result_from_state(_state_with_report(report))  # type: ignore[arg-type]
    assert [(s.n, s.title, s.type) for s in result.sources] == [
        (1, "EdgeFace", SourceType.ARXIV),
        (2, "https://example.org/ghost", SourceType.WEB),  # empty title falls back to URL
    ]
    assert result.sources[1].doi == "10.1/x"
    assert result.cost_usd == pytest.approx(0.42)
    assert result.inaccessible_sources == ["https://example.org/paywall"]
    assert result.plan is not None and result.plan["sub_questions"][0]["id"] == "q1"


def test_result_from_state_ignores_dangling_and_duplicate_citations() -> None:
    report = Report(
        markdown="x",
        citations=[
            Citation(n=1, source_id="s1"),
            Citation(n=1, source_id="s2"),
            Citation(n=3, source_id="missing"),
        ],
    )
    result = result_from_state(_state_with_report(report))  # type: ignore[arg-type]
    assert [s.n for s in result.sources] == [1]


def test_result_from_state_without_report_raises() -> None:
    with pytest.raises(RuntimeError):
        result_from_state(_state_with_report(None))  # type: ignore[arg-type]


def test_load_runner_honours_fake_flag() -> None:
    assert load_runner(Settings(USE_FAKE_RUNNER=True)) is fake_runner.run_research
    assert load_runner(Settings(USE_FAKE_RUNNER=False)) is not fake_runner.run_research


async def test_fake_runner_is_deterministic_and_emits_events() -> None:
    events: list[AgentEvent] = []

    async def emit(event: AgentEvent) -> None:
        events.append(event)

    job = ResearchJobInput(job_id="j", user_id="u", question="EdgeFace mi GhostFaceNet mi?")
    first = await fake_runner.run_research(job, emit)
    second = await fake_runner.run_research(job, emit)
    assert isinstance(first, RunnerResult)
    assert first == second
    assert len(first.sources) >= 5
    assert {e.type for e in events} == {
        "agent_started",
        "source_found",
        "agent_finished",
        "report_delta",
    }
    planner = next(
        e for e in events if e.data.get("agent") == "planner" and "sub_questions" in e.data
    )
    assert [q["id"] for q in planner.data["sub_questions"]] == ["q1", "q2", "q3"]
    finished = [e.data for e in events[: len(events) // 2] if e.type == "agent_finished"]
    assert all(d["tokens"] > 0 and d["cost_usd"] > 0 for d in finished)
    assert (
        "".join(e.data["markdown"] for e in events[: len(events) // 2] if e.type == "report_delta")
        == first.markdown
    )
    assert first.cost_usd == pytest.approx(sum(d["cost_usd"] for d in finished))
