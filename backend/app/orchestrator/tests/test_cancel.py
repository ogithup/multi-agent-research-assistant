import asyncio
import time
from typing import Any

import pytest

from app.agents.base import AgentContext
from app.llm import FakeLLM
from app.orchestrator import registry
from app.orchestrator.contracts import AgentEvent, ResearchPlan, SubQuestion
from app.orchestrator.events import RedisCancelSignal
from app.orchestrator.graph import GraphConfig, JobCancelledError, ResearchJob, run_research

FAST = GraphConfig(cancel_poll_s=0.02)


class FakeRedis:
    def __init__(self) -> None:
        self.keys: dict[str, int] = {}
        self.broken = False

    async def set(self, key: str, value: str, ex: int) -> None:
        self.keys[key] = ex

    async def exists(self, key: str) -> int:
        if self.broken:
            raise ConnectionError("down")
        return int(key in self.keys)


@pytest.fixture
def agents(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Planner, a searcher that can hang, and a log of what ran."""
    log: dict[str, Any] = {
        "ran": [],
        "hang": False,
        "interrupted": False,
        "hanging": asyncio.Event(),  # set once the hanging searcher is running
    }

    class Planner:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append("planner")
            questions = [SubQuestion(id=i, text=i, queries=[i]) for i in ("q1", "q2")]
            return {"plan": ResearchPlan(sub_questions=questions)}

    class Searcher:
        async def run_sub_question(self, sub: Any, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append(sub.id)
            if log["hang"] and sub.id == "q2":
                log["hanging"].set()
                try:
                    await asyncio.sleep(30)
                except asyncio.CancelledError:
                    log["interrupted"] = True
                    raise
            return {"candidates": [], "errors": []}

    class Reader:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            log["ran"].append("reader")
            return {"sources": []}

    for name, cls in (("planner", Planner), ("searcher", Searcher), ("reader", Reader)):
        monkeypatch.setitem(registry._AGENTS, name, cls)
    return log


def _ctx(events: list[AgentEvent]) -> AgentContext:
    async def emit(event: AgentEvent) -> None:
        events.append(event)

    return AgentContext(llm=FakeLLM({"writer": "r"}), emit=emit)


async def test_cancel_interrupts_a_running_agent_and_keeps_partial_state(
    agents: dict[str, Any],
) -> None:
    agents["hang"] = True
    signal = RedisCancelSignal(FakeRedis())
    events: list[AgentEvent] = []
    run = asyncio.create_task(
        run_research(ResearchJob("j1", "u", "q"), _ctx(events), config=FAST, cancel=signal)
    )
    await asyncio.wait_for(agents["hanging"].wait(), timeout=30)
    requested = time.monotonic()
    await signal.request("j1")
    with pytest.raises(JobCancelledError) as caught:
        await asyncio.wait_for(run, timeout=30)
    assert time.monotonic() - requested < 5  # FR-16: effective within 5 seconds
    assert agents["interrupted"] and "reader" not in agents["ran"]
    assert caught.value.state["plan"] is not None and caught.value.state["report"] is None
    assert events[-1].type == "failed" and events[-1].data["error_code"] == "CANCELLED"


async def test_job_cancelled_before_start_runs_no_agent(agents: dict[str, Any]) -> None:
    signal = RedisCancelSignal(FakeRedis())
    await signal.request("j1")
    with pytest.raises(JobCancelledError):
        await run_research(ResearchJob("j1", "u", "q"), _ctx([]), config=FAST, cancel=signal)
    assert agents["ran"] == []


async def test_other_jobs_and_a_broken_redis_do_not_cancel(agents: dict[str, Any]) -> None:
    redis = FakeRedis()
    signal = RedisCancelSignal(redis)
    await signal.request("other")
    job = ResearchJob("j1", "u", "q")
    assert (await run_research(job, _ctx([]), config=FAST, cancel=signal))["report"]
    redis.broken = True
    assert (await run_research(job, _ctx([]), config=FAST, cancel=signal))["report"]


async def test_outer_timeout_also_stops_the_running_agent(agents: dict[str, Any]) -> None:
    agents["hang"] = True
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(run_research(ResearchJob("j", "u", "q"), _ctx([])), timeout=0.2)
    assert agents["interrupted"]
