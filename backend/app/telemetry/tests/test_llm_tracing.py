"""S2-FU-2: gateway → generation, düğüm → span, job → trace hiyerarşisi."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import BaseModel

from app import telemetry
from app.llm import FakeLLM, LLMGateway, LLMProviderError
from app.llm.gateway import ProviderResponse
from app.llm.pricing import compute_cost
from app.telemetry.testing import RecordingTracer

CONFIG: dict[str, Any] = {
    "roles": {
        "planner": {"model": "claude-sonnet-5-5"},
        "searcher": {"model": "claude-haiku-5-5", "fallback": "claude-sonnet-5-5"},
        "writer": {"model": "claude-sonnet-5-5"},
    },
    "retry": {"max_attempts": 2, "base_delay_s": 0, "max_delay_s": 0},
    "timeout_s": 5,
}


class StubProvider:
    def __init__(self, script: list[ProviderResponse | Exception] | None = None) -> None:
        self.script = list(script or [])
        self.calls: list[str] = []

    async def generate(self, *, model: str, prompt: str, **_: Any) -> ProviderResponse:
        self.calls.append(model)
        item = self.script.pop(0) if self.script else ProviderResponse(f"ok:{prompt}", 100, 20)
        if isinstance(item, Exception):
            raise item
        return item


async def _no_sleep(_: float) -> None:
    return None


def _gateway(provider: StubProvider) -> LLMGateway:
    return telemetry.instrument_gateway(
        LLMGateway(provider, config=CONFIG, sleep=_no_sleep, budget_usd=10)
    )


@pytest.fixture
def tracer() -> Iterator[RecordingTracer]:
    rec = RecordingTracer()
    telemetry.set_tracer(rec)
    yield rec
    telemetry.set_tracer(None)


async def test_generation_nested_under_agent_span(tracer: RecordingTracer) -> None:
    gw = _gateway(StubProvider())
    with telemetry.job_trace(job_id="job-1", user_id="u1", question="EdgeFace?"):
        async with telemetry.agent_step("planner"):
            out = await gw.complete(role="planner", system="sys", prompt="plan et")
    assert out == "ok:plan et"

    gen = tracer.one("generation", "llm.planner")
    assert gen.path == "research > planner > llm.planner"
    assert gen.model == "claude-sonnet-5-5"
    assert gen.usage["input"] == 100 and gen.usage["output"] == 20
    assert gen.usage["total_cost"] == pytest.approx(compute_cost("claude-sonnet-5-5", 100, 20))
    assert gen.input[1] == {"role": "user", "content": "plan et"}
    assert gen.output == "ok:plan et"
    assert tracer.flushes == 1


async def test_retry_and_fallback_attempts_are_visible(tracer: RecordingTracer) -> None:
    provider = StubProvider(
        [
            LLMProviderError("529 overloaded"),
            LLMProviderError("529 overloaded"),
            ProviderResponse("kurtardı", 10, 5),
        ]
    )
    gw = _gateway(provider)
    with telemetry.job_trace(job_id="job-2", user_id=None, question="q"):
        assert await gw.complete(role="searcher", system="s", prompt="p") == "kurtardı"

    gens = tracer.find("generation", "llm.searcher")
    assert (
        [g.model for g in gens]
        == provider.calls
        == [
            "claude-haiku-5-5",
            "claude-haiku-5-5",
            "claude-sonnet-5-5",
        ]
    )
    assert [g.level for g in gens] == ["ERROR", "ERROR", "DEFAULT"]
    assert "529 overloaded" in (gens[0].status_message or "")


async def test_structured_output_and_parallel_roles(tracer: RecordingTracer) -> None:
    class Plan(BaseModel):
        n: int

    provider = StubProvider()

    async def fake_generate(*, model: str, prompt: str, **_: Any) -> ProviderResponse:
        await asyncio.sleep(0.01 if "a" in prompt else 0)  # sıralar karışsın
        return ProviderResponse('{"n": 1}', 1, 1)

    provider.generate = fake_generate  # type: ignore[method-assign]
    gw = _gateway(provider)

    async def branch(agent: str, prompt: str) -> Any:
        async with telemetry.agent_step(agent):
            return await gw.complete(role=agent, system="s", prompt=prompt, schema=Plan)

    with telemetry.job_trace(job_id="job-3", user_id="u", question="q"):
        res = await asyncio.gather(branch("searcher", "a"), branch("writer", "b"))

    assert all(isinstance(r, Plan) for r in res)
    assert tracer.one("generation", "llm.searcher").path == "research > searcher > llm.searcher"
    assert tracer.one("generation", "llm.writer").path == "research > writer > llm.writer"
    assert tracer.one("generation", "llm.writer").metadata["structured"] is True


async def test_content_capture_can_be_disabled(
    tracer: RecordingTracer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TELEMETRY_CAPTURE_CONTENT", "false")
    gw = _gateway(StubProvider())
    with telemetry.job_trace(job_id="job-4", user_id="u", question="q"):
        await gw.complete(role="writer", system="gizli", prompt="belge")
    gen = tracer.one("generation", "llm.writer")
    assert gen.input is None and gen.output is None
    assert gen.usage["input"] == 100  # sayılar yine gider


async def test_long_prompt_is_clipped(
    tracer: RecordingTracer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TELEMETRY_MAX_CHARS", "10")
    gw = _gateway(StubProvider())
    with telemetry.job_trace(job_id="job-5", user_id="u", question="q"):
        await gw.complete(role="writer", system="s", prompt="x" * 50)
    content = tracer.one("generation", "llm.writer").input[1]["content"]
    assert content.startswith("x" * 10) and "kırpıldı" in content


async def test_telemetry_failure_never_breaks_llm_call() -> None:
    class Broken(RecordingTracer):
        def generation(self, **_: Any) -> None:
            raise RuntimeError("langfuse down")

    telemetry.set_tracer(Broken())
    try:
        gw = _gateway(StubProvider())
        assert await gw.complete(role="writer", system="s", prompt="p") == "ok:p"
    finally:
        telemetry.set_tracer(None)


async def test_instrument_is_idempotent_and_keeps_ledger() -> None:
    provider = StubProvider()
    gw = _gateway(provider)
    assert telemetry.instrument_gateway(gw) is gw
    assert isinstance(gw.provider, telemetry.TracedProvider)
    assert not isinstance(gw.provider.inner, telemetry.TracedProvider)
    await gw.complete(role="writer", system="s", prompt="p")
    assert gw.ledger.total_tokens == 120  # gateway'in kendi maliyet defteri bozulmadı


async def test_fake_llm_is_traced_too(tracer: RecordingTracer) -> None:
    fake = telemetry.instrument_gateway(FakeLLM({"writer": "rapor"}))
    with telemetry.job_trace(job_id="job-6", user_id="u", question="q"):
        async with telemetry.agent_step("writer"):
            assert await fake.complete(role="writer", system="s", prompt="p") == "rapor"
    gen = tracer.one("generation", "llm.writer")
    assert gen.model == "fake" and gen.output == "rapor"
    assert gen.path == "research > writer > llm.writer"


async def test_role_context_without_gateway() -> None:
    assert telemetry.current_llm_role() is None
    with telemetry.llm_role("critic"):
        assert telemetry.current_llm_role() == "critic"
    assert telemetry.current_llm_role() is None
