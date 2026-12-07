from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.base import AgentContext
from app.llm import FakeLLM
from app.orchestrator import registry
from app.orchestrator.contracts import (
    AgentEvent,
    Analysis,
    Critique,
    CritiqueVerdict,
    Report,
    ResearchParams,
    ResearchPlan,
    SubQuestion,
)
from app.orchestrator.graph import GraphConfig, ResearchJob, run_research
from app.schemas.events import CritiqueEvent

ON = GraphConfig(critic_enabled=True)
APPROVE = Critique(round=1, verdict=CritiqueVerdict.APPROVE)
REANALYZE = Critique(round=1, verdict=CritiqueVerdict.REANALYZE, gaps=["table"])
MORE = Critique(
    round=1,
    verdict=CritiqueVerdict.NEED_EVIDENCE,
    gaps=["IJB-C eksik"],
    followup_queries=["a", "b", "c", "d"],
)


@pytest.fixture
def pipeline(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fake agents; `verdicts` is consumed in order and the last one repeats."""
    log: dict[str, Any] = {"ran": [], "verdicts": [APPROVE], "searched": [], "read_plans": []}

    class Planner:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append("planner")
            question = SubQuestion(id="q1", text="q1", queries=["q1"])
            return {"plan": ResearchPlan(sub_questions=[question])}

    class Searcher:
        async def run_sub_question(self, sub: Any, state: Any, ctx: Any) -> dict[str, Any]:
            log["searched"].append(sub)
            return {"candidates": [], "errors": []}

    def step(name: str, result: dict[str, Any]) -> type:
        class Step:
            async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
                log["ran"].append(name)
                if name == "reader":
                    log["read_plans"].append([s.id for s in state["plan"].sub_questions])
                return result

        return Step

    class Critic:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append("critic")
            done = log["ran"].count("critic")
            verdict = log["verdicts"][min(done, len(log["verdicts"])) - 1]
            if isinstance(verdict, Exception):
                raise verdict
            return {"critique": verdict}

    agents = {
        "planner": Planner,
        "searcher": Searcher,
        "reader": step("reader", {"sources": []}),
        "analyst": step("analyst", {"analysis": Analysis()}),
        "critic": Critic,
        "writer": step("writer", {"report": Report(markdown="ok")}),
    }
    for name, agent in agents.items():
        monkeypatch.setitem(registry._AGENTS, name, agent)
    return log


async def _run(config: GraphConfig = ON, **params: Any) -> tuple[Any, list[AgentEvent]]:
    events: list[AgentEvent] = []

    async def emit(event: AgentEvent) -> None:
        events.append(event)

    job = ResearchJob("j1", "u1", "soru", ResearchParams(**params))
    final = await run_research(job, AgentContext(llm=FakeLLM(), emit=emit), config=config)
    return final, events


def _critiques(events: list[AgentEvent]) -> list[CritiqueEvent]:
    return [CritiqueEvent.model_validate(e.data) for e in events if e.type == "critique"]


async def test_approval_goes_straight_to_the_writer(pipeline: dict[str, Any]) -> None:
    final, events = await _run()
    assert pipeline["ran"] == ["planner", "reader", "analyst", "critic", "writer"]
    assert final["critic_rounds"] == 1
    assert [(c.round, c.verdict) for c in _critiques(events)] == [(1, "approved")]


async def test_need_evidence_searches_the_followups_then_reads_again(
    pipeline: dict[str, Any],
) -> None:
    pipeline["verdicts"] = [MORE, APPROVE]
    final, events = await _run()
    assert pipeline["ran"] == [
        "planner",
        *["reader", "analyst", "critic"] * 2,
        "writer",
    ]
    followups = pipeline["searched"][1:]
    assert sorted((s.id, s.queries) for s in followups) == [
        ("followup-1-1", ["a", "b", "c"]),
        ("followup-1-2", ["d"]),
    ]
    # The Reader knows the follow-ups, the stored plan does not change.
    assert pipeline["read_plans"] == [["q1"], ["q1", "followup-1-1", "followup-1-2"]]
    assert [s.id for s in final["plan"].sub_questions] == ["q1"]
    assert [c.verdict for c in _critiques(events)] == ["needs_more_evidence", "approved"]
    assert _critiques(events)[0].gaps == ["IJB-C eksik"]


async def test_reanalyze_runs_the_analyst_again_without_searching(
    pipeline: dict[str, Any],
) -> None:
    pipeline["verdicts"] = [REANALYZE, APPROVE]
    await _run()
    assert pipeline["ran"] == [
        "planner",
        "reader",
        "analyst",
        "critic",
        "analyst",
        "critic",
        "writer",
    ]
    assert len(pipeline["searched"]) == 1


@pytest.mark.parametrize("rounds", [1, 2, 5])
async def test_reviews_stop_at_the_round_limit(pipeline: dict[str, Any], rounds: int) -> None:
    pipeline["verdicts"] = [MORE]  # never satisfied
    final, events = await _run(max_critic_rounds=rounds)
    assert pipeline["ran"].count("critic") == rounds == final["critic_rounds"]
    assert pipeline["ran"][-3:] == ["reader", "analyst", "writer"]  # last fix, then write
    assert [c.round for c in _critiques(events)] == list(range(1, rounds + 1))


@pytest.mark.parametrize(
    ("config", "params"),
    [(GraphConfig(critic_enabled=False), {}), (ON, {"max_critic_rounds": 0})],
)
async def test_critic_can_be_switched_off(
    pipeline: dict[str, Any], config: GraphConfig, params: dict[str, Any]
) -> None:
    await _run(config, **params)
    assert "critic" not in pipeline["ran"]


async def test_flag_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FEATURE_CRITIC", raising=False)
    assert GraphConfig().critic_enabled is False
    monkeypatch.setenv("FEATURE_CRITIC", "true")
    assert GraphConfig().critic_enabled is True


async def test_missing_critic_agent_is_skipped(
    pipeline: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.orchestrator.graph.has_agent", lambda name: name != "critic")
    await _run()
    assert pipeline["ran"] == ["planner", "reader", "analyst", "writer"]


async def test_failing_critic_does_not_fail_the_job(pipeline: dict[str, Any]) -> None:
    pipeline["verdicts"] = [MORE, RuntimeError("boom")]
    final, _ = await _run()
    assert pipeline["ran"][-2:] == ["critic", "writer"]
    assert final["critique"] is None and [e.agent for e in final["errors"]] == ["critic"]


async def test_resume_keeps_the_finished_reviews(
    pipeline: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    class CrashingWriter:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            pipeline["ran"].append("writer")
            if pipeline["ran"].count("writer") == 1:
                raise RuntimeError("worker died")
            return {"report": Report(markdown=state["critique"].verdict)}

    monkeypatch.setitem(registry._AGENTS, "writer", CrashingWriter)
    pipeline["verdicts"] = [MORE, APPROVE]
    saver = InMemorySaver()
    job = ResearchJob("j1", "u1", "soru")
    ctx = AgentContext(llm=FakeLLM())
    with pytest.raises(RuntimeError):
        await run_research(job, ctx, config=ON, checkpointer=saver)
    final = await run_research(job, ctx, config=ON, checkpointer=saver)
    assert pipeline["ran"].count("critic") == 2 == final["critic_rounds"]
    report = final["report"]
    assert report is not None and report.markdown == "approve"
