from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.base import AgentContext
from app.llm import FakeLLM
from app.orchestrator import registry
from app.orchestrator.checkpointer import checkpoint_serde
from app.orchestrator.contracts import (
    AgentEvent,
    Report,
    ResearchParams,
    ResearchPlan,
    SubQuestion,
)
from app.orchestrator.graph import (
    GraphConfig,
    PlanApprovalRequiredError,
    ResearchJob,
    run_research,
)

ON = GraphConfig(plan_approval_enabled=True)
ASK = ResearchParams(approve_plan=True)


def _plan(*topics: str, ids: str = "q") -> ResearchPlan:
    return ResearchPlan(sub_questions=[SubQuestion(id=ids, text=t, queries=[t]) for t in topics])


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    log: list[str] = []

    class Planner:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log.append("planner")
            await ctx.llm.complete(role="planner", system="s", prompt="p")
            return {"plan": _plan("draft a", "draft b")}

    class Searcher:
        async def run_sub_question(self, sub: Any, state: Any, ctx: Any) -> dict[str, Any]:
            log.append(f"{sub.id}:{sub.text}")
            return {"candidates": [], "errors": []}

    class Reader:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            return {"sources": []}

    class Writer:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log.append("writer")
            return {"report": Report(markdown="ok")}

    agents = {"planner": Planner, "searcher": Searcher, "reader": Reader, "writer": Writer}
    for name, agent in agents.items():
        monkeypatch.setitem(registry._AGENTS, name, agent)
    monkeypatch.setattr("app.orchestrator.graph.has_agent", lambda name: name == "writer")
    return log


class Run:
    def __init__(self, params: ResearchParams = ASK, config: GraphConfig = ON) -> None:
        self.saver = InMemorySaver(serde=checkpoint_serde())
        self.job = ResearchJob("j1", "u", "q", params)
        self.config = config
        self.events: list[AgentEvent] = []

    async def __call__(self, approved: ResearchPlan | None = None) -> Any:
        async def emit(event: AgentEvent) -> None:
            self.events.append(event)

        self.llm = FakeLLM({"planner": "x"})  # every run is a new worker process
        return await run_research(
            self.job,
            AgentContext(llm=self.llm, emit=emit),
            config=self.config,
            checkpointer=self.saver,
            approved_plan=approved,
        )


async def test_pauses_after_planning_without_a_terminal_event(ran: list[str]) -> None:
    run = Run()
    with pytest.raises(PlanApprovalRequiredError) as paused:
        await run()
    plan = paused.value.state["plan"]
    assert plan is not None and [s.text for s in plan.sub_questions] == ["draft a", "draft b"]
    assert len(paused.value.state["cost"].entries) == 1
    assert ran == ["planner"]
    assert {e.type for e in run.events} == {"agent_started", "agent_finished"}

    # A retry without a decision stays paused and does not plan (or bill) again.
    with pytest.raises(PlanApprovalRequiredError):
        await run()
    assert ran == ["planner"]


async def test_resumes_with_the_edited_plan(ran: list[str]) -> None:
    run = Run()
    with pytest.raises(PlanApprovalRequiredError):
        await run()
    final = await run(_plan("edited", "added", ids="same"))
    assert ran[0] == "planner" and ran[-1] == "writer"
    assert sorted(ran[1:-1]) == ["q1:edited", "q2:added"]
    assert [s.id for s in final["plan"].sub_questions] == ["q1", "q2"]
    assert len(final["cost"].entries) == 1  # the planner's cost survived the pause
    assert run.events[-1].type == "completed"


@pytest.mark.parametrize(
    ("params", "config"),
    [(ResearchParams(), ON), (ASK, GraphConfig(plan_approval_enabled=False))],
)
async def test_runs_straight_through_unless_asked_and_enabled(
    ran: list[str], params: ResearchParams, config: GraphConfig
) -> None:
    final = await Run(params, config)()
    assert ran[-1] == "writer" and final["report"] is not None


async def test_pausing_without_a_checkpointer_fails_loudly(ran: list[str]) -> None:
    with pytest.raises(RuntimeError, match="checkpointer"):
        await run_research(
            ResearchJob("j2", "u", "q", ASK), AgentContext(llm=FakeLLM({"planner": "x"})), config=ON
        )
    assert ran == ["planner"]


async def test_flag_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FEATURE_PLAN_APPROVAL", raising=False)
    assert GraphConfig().plan_approval_enabled is False
    monkeypatch.setenv("FEATURE_PLAN_APPROVAL", "1")
    assert GraphConfig().plan_approval_enabled is True
