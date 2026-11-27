import pytest
from pydantic import ValidationError

from app.agents.base import AgentContext
from app.orchestrator.contracts import (
    CostEntry,
    CostLedger,
    ResearchPlan,
    SubQuestion,
)
from app.orchestrator.registry import get_agent, has_agent, register_agent, unregister_agent
from app.orchestrator.state import initial_state


def test_plan_requires_query_per_sub_question() -> None:
    with pytest.raises(ValidationError):
        SubQuestion(id="q1", text="x", queries=[])
    plan = ResearchPlan(sub_questions=[SubQuestion(id="q1", text="x", queries=["a"])])
    assert plan.sub_questions[0].id == "q1"


def test_contracts_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        SubQuestion(id="q1", text="x", queries=["a"], bogus=1)  # type: ignore[call-arg]


def test_cost_ledger_is_immutable_update() -> None:
    ledger = CostLedger()
    new = ledger.add(
        CostEntry(role="planner", model="m", input_tokens=10, output_tokens=5, cost_usd=0.1)
    )
    assert ledger.total_usd == 0 and new.total_usd == pytest.approx(0.1)
    assert new.total_tokens == 15


def test_initial_state_defaults() -> None:
    st = initial_state(job_id="j", user_id="u", question="q")
    assert st["critic_rounds"] == 0 and st["plan"] is None and st["params"].max_critic_rounds == 2


async def test_register_agent_decorator() -> None:
    @register_agent("dummy")
    class Dummy:
        async def run(self, state, ctx):  # type: ignore[no-untyped-def]
            return {"critic_rounds": 1}

    try:
        assert has_agent("dummy")
        agent = get_agent("dummy")
        assert agent.name == "dummy"
        out = await agent.run(
            initial_state(job_id="j", user_id="u", question="q"), AgentContext(llm=None)
        )  # type: ignore[arg-type]
        assert out == {"critic_rounds": 1}
    finally:
        unregister_agent("dummy")
    with pytest.raises(KeyError):
        get_agent("dummy")
