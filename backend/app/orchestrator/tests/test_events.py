import asyncio

import pytest

from app.agents.base import AgentContext, LLMClient
from app.llm import FakeLLM
from app.llm.gateway import LLMGateway, ProviderResponse
from app.orchestrator.contracts import AgentEvent
from app.orchestrator.events import agent_step_events, emit, source_found


class _Provider:
    async def generate(self, **kwargs: object) -> ProviderResponse:
        await asyncio.sleep(0)
        size = len(str(kwargs["prompt"]))
        return ProviderResponse(text="ok", input_tokens=size, output_tokens=1)


def _ctx(events: list[AgentEvent], llm: LLMClient | None = None) -> AgentContext:
    async def sink(event: AgentEvent) -> None:
        events.append(event)

    return AgentContext(llm=llm or FakeLLM({}), emit=sink)


async def test_step_emits_started_and_finished() -> None:
    events: list[AgentEvent] = []
    async with agent_step_events(_ctx(events), "searcher", sub_question_id="q2") as extra:
        extra["found"] = 3
    assert [e.type for e in events] == ["agent_started", "agent_finished"]
    assert events[0].data["sub_question_id"] == "q2" and "ts" in events[0].data
    done = events[1].data
    assert done["found"] == 3 and done["tokens"] == 0 and "duration_ms" in done


async def test_failed_step_reports_error_and_reraises() -> None:
    events: list[AgentEvent] = []
    with pytest.raises(ValueError, match="boom"):
        async with agent_step_events(_ctx(events), "reader"):
            raise ValueError("boom")
    assert events[-1].type == "agent_finished" and events[-1].data["error"] == "ValueError"


async def test_parallel_steps_count_only_their_own_tokens() -> None:
    events: list[AgentEvent] = []
    gateway = LLMGateway(_Provider())
    ctx = _ctx(events, gateway)

    async def step(name: str, prompt: str) -> None:
        async with agent_step_events(ctx, name):
            await gateway.complete(role="searcher", system="s", prompt=prompt)

    await asyncio.gather(step("a", "x" * 10), step("b", "y" * 20))
    tokens = {e.data["agent"]: e.data["tokens"] for e in events if e.type == "agent_finished"}
    assert tokens == {"a": 11, "b": 21}
    assert gateway.ledger.total_tokens == 32


async def test_broken_sink_never_fails_the_job() -> None:
    async def sink(event: AgentEvent) -> None:
        raise ConnectionError("redis down")

    ctx = AgentContext(llm=FakeLLM({}), emit=sink)
    await emit(ctx, "agent_started", agent="planner")
    await source_found(ctx, source_id="s1", title="t", url="https://a.org")
