from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.base import AgentContext
from app.llm import FakeLLM
from app.orchestrator import registry
from app.orchestrator.checkpointer import checkpoint_serde, to_psycopg_url
from app.orchestrator.contracts import (
    CostLedger,
    Report,
    ResearchPlan,
    SourceCandidate,
    SubQuestion,
)
from app.orchestrator.graph import ResearchJob, run_research


@pytest.fixture
def agents(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    log: dict[str, Any] = {"ran": [], "crash": True, "seen_cost": None}

    class Planner:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append("planner")
            await ctx.llm.complete(role="planner", system="s", prompt="p")
            questions = [SubQuestion(id=i, text=i, queries=[i]) for i in ("q1", "q2")]
            return {"plan": ResearchPlan(sub_questions=questions)}

    class Searcher:
        async def run_sub_question(self, sub: Any, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append(sub.id)
            found = SourceCandidate(url=f"https://{sub.id}.org", title="t", sub_question_id=sub.id)
            return {"candidates": [found], "errors": []}

    class Reader:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append("reader")
            return {"sources": []}

    class Writer:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append("writer")
            if log["crash"]:
                raise ConnectionError("worker died")
            log["seen_cost"] = ctx.llm.ledger
            return {"report": Report(markdown=f"{len(state['candidates'])} candidates")}

    for name, cls in (
        ("planner", Planner),
        ("searcher", Searcher),
        ("reader", Reader),
        ("writer", Writer),
    ):
        monkeypatch.setitem(registry._AGENTS, name, cls)
    return log


async def test_rerun_continues_after_the_last_finished_step(agents: dict[str, Any]) -> None:
    saver = InMemorySaver(serde=checkpoint_serde())
    job = ResearchJob("j1", "u", "q")
    with pytest.raises(ConnectionError):
        await run_research(job, AgentContext(llm=FakeLLM({"planner": "x"})), checkpointer=saver)

    agents["ran"].clear()
    agents["crash"] = False
    llm = FakeLLM({})  # a new process starts with an empty ledger
    final = await run_research(job, AgentContext(llm=llm), checkpointer=saver)
    assert agents["ran"] == ["writer"]
    assert final["report"] is not None and final["report"].markdown == "2 candidates"
    assert isinstance(agents["seen_cost"], CostLedger) and len(agents["seen_cost"].entries) == 1

    agents["ran"].clear()
    again = await run_research(job, AgentContext(llm=llm), checkpointer=saver)
    assert agents["ran"] == [] and again["report"] == final["report"]


async def test_jobs_do_not_share_checkpoints(agents: dict[str, Any]) -> None:
    agents["crash"] = False
    saver = InMemorySaver(serde=checkpoint_serde())
    for job_id in ("a", "b"):
        ctx = AgentContext(llm=FakeLLM({"planner": "x"}))
        await run_research(ResearchJob(job_id, "u", "q"), ctx, checkpointer=saver)
    assert agents["ran"].count("planner") == 2


def test_database_url_is_converted_for_psycopg() -> None:
    url = "postgresql+asyncpg://mara:secret@postgres:5432/mara"
    assert to_psycopg_url(url) == "postgresql://mara:secret@postgres:5432/mara"
    with pytest.raises(ValueError, match="PostgreSQL"):
        to_psycopg_url("sqlite+aiosqlite:///:memory:")
