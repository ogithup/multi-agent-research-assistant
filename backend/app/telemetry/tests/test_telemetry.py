from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app import telemetry
from app.telemetry import metrics
from app.telemetry.tracing import LangfuseTracer, NoopTracer, init_telemetry


class _Obs:
    def __init__(self, log: list[tuple[str, dict[str, Any]]], kind: str, **kw: Any) -> None:
        self.id = kw.get("id") or f"{kind}-{len(log)}"
        self.kind, self.log = kind, log
        log.append((kind, kw))

    def update(self, **kw: Any) -> None:
        self.log.append((f"{self.kind}.update", kw))

    def end(self, **kw: Any) -> None:
        self.log.append((f"{self.kind}.end", kw))


class FakeLangfuse:
    """langfuse.Langfuse v2 istemcisinin kullandığımız alt kümesi."""

    def __init__(self) -> None:
        self.log: list[tuple[str, dict[str, Any]]] = []
        self.flushed = 0

    def trace(self, **kw: Any) -> _Obs:
        return _Obs(self.log, "trace", **kw)

    def span(self, **kw: Any) -> _Obs:
        return _Obs(self.log, "span", **kw)

    def generation(self, **kw: Any) -> _Obs:
        return _Obs(self.log, "generation", **kw)

    def flush(self) -> None:
        self.flushed += 1


@pytest.fixture
def fake() -> Any:
    client = FakeLangfuse()
    telemetry.set_tracer(LangfuseTracer(client))
    yield client
    telemetry.set_tracer(None)


def _sample(name: str, labels: dict[str, str]) -> float:
    v = metrics.REGISTRY.get_sample_value(name, labels)
    return v or 0.0


def test_init_without_keys_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert isinstance(init_telemetry(), NoopTracer)
    assert isinstance(init_telemetry(enabled=False, public_key="a", secret_key="b"), NoopTracer)
    telemetry.set_tracer(None)


async def test_job_agent_llm_hierarchy(fake: FakeLangfuse) -> None:
    before = _sample(
        "mara_llm_tokens_total", {"role": "planner", "model": "m", "direction": "input"}
    )
    with telemetry.job_trace(job_id="j1", user_id="u1", question="q") as job:
        assert telemetry.current_trace_id() == "j1"
        async with telemetry.agent_step("planner", input={"q": "q"}):
            telemetry.on_llm_call(
                telemetry.LLMCallEvent(
                    role="planner",
                    model="m",
                    input_tokens=100,
                    output_tokens=20,
                    cost_usd=0.01,
                    latency_ms=250,
                )
            )
        job.update(metadata={"status": "completed", "cost_usd": 0.01})
    assert telemetry.current_trace_id() is None

    kinds = [k for k, _ in fake.log]
    assert kinds[:2] == ["trace", "span"]
    trace_kw = fake.log[0][1]
    assert trace_kw["id"] == "j1"
    assert trace_kw["user_id"] == "u1"
    span_kw = fake.log[1][1]
    gen = next(kw for k, kw in fake.log if k == "generation")
    assert gen["trace_id"] == "j1"
    assert gen["parent_observation_id"] == "span-1"
    assert gen["usage"]["total"] == 120
    assert gen["usage"]["total_cost"] == 0.01
    assert span_kw["trace_id"] == "j1"
    assert fake.flushed == 1
    after = _sample(
        "mara_llm_tokens_total", {"role": "planner", "model": "m", "direction": "input"}
    )
    assert after - before == 100


async def test_parallel_searchers_keep_their_own_span(fake: FakeLangfuse) -> None:
    async def searcher(i: int) -> None:
        async with telemetry.agent_step(f"searcher-{i}"):
            await asyncio.sleep(0.01 * (3 - i))
            telemetry.on_llm_call(telemetry.LLMCallEvent(role="searcher", model="m"))

    with telemetry.job_trace(job_id="j2", user_id=None, question="q"):
        await asyncio.gather(*(searcher(i) for i in range(3)))

    spans = {kw["name"]: kw for k, kw in fake.log if k == "span"}
    span_ids = {}
    for idx, (k, kw) in enumerate(fake.log):
        if k == "span":
            span_ids[f"span-{idx}"] = kw["name"]
    gens = [kw for k, kw in fake.log if k == "generation"]
    assert len(spans) == 3
    assert len(gens) == 3
    assert {span_ids[g["parent_observation_id"]] for g in gens} == set(spans)


async def test_agent_error_is_recorded_and_reraised(fake: FakeLangfuse) -> None:
    class BudgetExceededError(Exception):
        error_code = "BUDGET_EXCEEDED"

    before = _sample(
        "mara_agent_errors_total", {"agent": "writer", "error_code": "BUDGET_EXCEEDED"}
    )
    with (
        pytest.raises(BudgetExceededError),
        telemetry.job_trace(job_id="j3", user_id=None, question="q"),
    ):
        async with telemetry.agent_step("writer"):
            raise BudgetExceededError("limit")
    ends = [kw for k, kw in fake.log if k == "span.end"]
    assert ends[-1]["level"] == "ERROR"
    after = _sample("mara_agent_errors_total", {"agent": "writer", "error_code": "BUDGET_EXCEEDED"})
    assert after - before == 1
    assert _sample("mara_research_jobs_total", {"status": "failed"}) >= 1


def test_sdk_failure_never_breaks_job() -> None:
    class Broken(FakeLangfuse):
        def trace(self, **kw: Any) -> _Obs:
            raise RuntimeError("langfuse down")

        def generation(self, **kw: Any) -> _Obs:
            raise RuntimeError("langfuse down")

    telemetry.set_tracer(LangfuseTracer(Broken()))
    try:
        with telemetry.job_trace(job_id="j4", user_id=None, question="q"):
            telemetry.on_llm_call(telemetry.LLMCallEvent(role="writer", model="m"))
    finally:
        telemetry.set_tracer(None)


def test_structlog_processor_adds_ids() -> None:
    with telemetry.bind_job("j5"):
        ev = telemetry.structlog_trace_processor(None, "info", {"event": "x"})
    assert ev == {"event": "x", "job_id": "j5", "trace_id": "j5"}
    assert telemetry.structlog_trace_processor(None, "info", {"event": "y"}) == {"event": "y"}


def test_metrics_render() -> None:
    body, ctype = metrics.render()
    assert b"mara_research_jobs_total" in body
    assert ctype.startswith("text/plain")
