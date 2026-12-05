"""S2-FU-2: traced_node, özetleyiciler, finish_job."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest

from app import telemetry
from app.orchestrator.contracts import (
    CostEntry,
    CostLedger,
    Report,
    Source,
    SubQuestion,
)
from app.orchestrator.state import initial_state
from app.telemetry.testing import RecordingTracer


@pytest.fixture
def tracer() -> Iterator[RecordingTracer]:
    rec = RecordingTracer()
    telemetry.set_tracer(rec)
    yield rec
    telemetry.set_tracer(None)


async def test_traced_node_records_small_summaries(tracer: RecordingTracer) -> None:
    async def reader(state: Any) -> dict[str, Any]:
        return {
            "sources": [Source(id="s1", url="https://a", title="A", content="x" * 100_000)],
            "cost": CostLedger().add(CostEntry(role="reader", model="m", cost_usd=0.25)),
        }

    state = initial_state(job_id="j", user_id="u", question="EdgeFace mi GhostFaceNet mi?")
    node = telemetry.traced_node("reader", reader)
    with telemetry.job_trace(job_id="j", user_id="u", question=state["question"]):
        update = await node(state)

    assert len(update["sources"]) == 1
    span = tracer.one("span", "reader")
    assert span.ended and span.level == "DEFAULT"
    assert span.input["question"] == "EdgeFace mi GhostFaceNet mi?"
    assert "user_id" not in span.input and "candidates" not in span.input
    assert span.output == {"sources": {"count": 1}, "cost_usd": 0.25}
    assert len(str(span.output)) < 200  # 100 KB içerik span'e yazılmadı


async def test_send_payload_and_parallel_copies(tracer: RecordingTracer) -> None:
    async def searcher(payload: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0)
        return {"candidates": [payload["sub_question"].id]}

    node = telemetry.traced_node("searcher", searcher)
    subs = [SubQuestion(id=f"q{i}", text=f"alt soru {i}", queries=["x"]) for i in range(4)]
    with telemetry.job_trace(job_id="j", user_id="u", question="q"):
        await asyncio.gather(*(node({"sub_question": s}) for s in subs))

    spans = tracer.find("span", "searcher")
    assert len(spans) == 4
    assert all(s.parent is tracer.trace("j") for s in spans)
    assert sorted(s.input["sub_question"]["id"] for s in spans) == ["q0", "q1", "q2", "q3"]


async def test_traced_node_error_marks_span(tracer: RecordingTracer) -> None:
    async def analyst(state: Any) -> dict[str, Any]:
        raise ValueError("şema bozuk")

    with (
        pytest.raises(ValueError, match="şema bozuk"),
        telemetry.job_trace(job_id="j", user_id="u", question="q"),
    ):
        await telemetry.traced_node("analyst", analyst)({})
    span = tracer.one("span", "analyst")
    assert span.level == "ERROR" and "ValueError" in (span.status_message or "")
    assert tracer.trace("j").metadata["status"] == "failed"


async def test_traced_node_keeps_signature_for_langgraph() -> None:
    async def node(state: dict[str, Any], config: Any) -> dict[str, Any]:
        return {"seen": config}

    wrapped = telemetry.traced_node("planner", node)
    import inspect

    assert list(inspect.signature(wrapped).parameters) == ["state", "config"]
    assert await wrapped({}, config={"k": 1}) == {"seen": {"k": 1}}


async def test_broken_summarizer_does_not_break_node(tracer: RecordingTracer) -> None:
    def boom(_: Any) -> Any:
        raise RuntimeError("x")

    async def node(state: Any) -> dict[str, Any]:
        return {"ok": True}

    wrapped = telemetry.traced_node("writer", node, input_fn=boom, output_fn=boom)
    assert await wrapped({}) == {"ok": True}
    assert tracer.one("span", "writer").output is None


async def test_finish_job_writes_output_and_metadata(tracer: RecordingTracer) -> None:
    final = initial_state(job_id="j", user_id="u", question="q")
    final["sources"] = [
        Source(id="s1", url="a", title="A"),
        Source(id="s2", url="b", title="B", accessible=False, error="403"),
    ]
    final["report"] = Report(markdown="# Rapor", summary="kısa özet", partial=True)
    final["cost"] = CostLedger().add(CostEntry(role="writer", model="m", cost_usd=0.4))
    final["critic_rounds"] = 1

    with telemetry.job_trace(job_id="j", user_id="u", question="q") as job:
        telemetry.finish_job(job, final)

    trace = tracer.trace("j")
    assert trace.output["summary"] == "kısa özet"
    assert trace.output["inaccessible_sources"] == 1 and trace.output["report_chars"] == 7
    assert trace.metadata["status"] == "completed" and trace.metadata["partial"] is True
    assert trace.metadata["cost_usd"] == pytest.approx(0.4)


def test_render_tree_for_debugging() -> None:
    rec = RecordingTracer()
    h = rec.start_trace(trace_id="t", name="research", user_id=None, input=None, metadata={})
    s = rec.start_span(trace_id="t", parent=None, name="planner", input=None, metadata={})
    h.update(output="x")
    s.end()
    assert rec.render("t") == "trace:research\n  span:planner"


def test_job_trace_can_skip_job_metrics(
    tracer: RecordingTracer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """job_service metrikleri kendisi yazıyor: job_trace onları ikinci kez saymamalı."""

    def no_metrics() -> Any:
        raise AssertionError("job metrikleri yazılmamalıydı")

    monkeypatch.setattr("app.telemetry.hooks._metrics", no_metrics)
    with telemetry.job_trace(job_id="jm", user_id="u", question="q", record_metrics=False) as h:
        h.update(metadata={"status": "completed", "cost_usd": 0.1})
    assert tracer.trace("jm").metadata["status"] == "completed"
    assert tracer.flushes == 1
