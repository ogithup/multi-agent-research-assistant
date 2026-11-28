"""Gözlemlenebilirlik katmanı (sahibi: Furkan).

Diğer modüller sadece buradaki fonksiyonları kullanır; Langfuse/Prometheus
detayları dışarı sızmaz. Telemetri hatası asla job'u düşürmez.

    # worker / job runner (Muhammed)
    with telemetry.job_trace(job_id=..., user_id=..., question=...):
        await graph.ainvoke(...)

    # orchestrator node sarmalayıcı (Oğuz)
    async with telemetry.agent_step("searcher", input={"q": sub_q}) as step:
        out = await agent.run(state, ctx)
        step.update(output=summary)

    # LLM gateway (Oğuz)
    telemetry.on_llm_call(LLMCallEvent(role="planner", model=..., ...))

    # /metrics (Muhammed)
    body, content_type = telemetry.metrics.render()
"""

from app.telemetry import metrics
from app.telemetry.context import (
    bind_job,
    current_job_id,
    current_trace_id,
    structlog_trace_processor,
)
from app.telemetry.hooks import LLMCallEvent, agent_step, job_trace, on_llm_call
from app.telemetry.tracing import NoopTracer, Tracer, get_tracer, init_telemetry, set_tracer

__all__ = [
    "LLMCallEvent",
    "NoopTracer",
    "Tracer",
    "agent_step",
    "bind_job",
    "current_job_id",
    "current_trace_id",
    "get_tracer",
    "init_telemetry",
    "job_trace",
    "metrics",
    "on_llm_call",
    "set_tracer",
    "structlog_trace_processor",
]
