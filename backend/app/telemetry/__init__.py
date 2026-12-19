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

Sprint 2 (S2-FU-2):

    # LLM gateway fabrikası (Oğuz): her sağlayıcı çağrısı = generation
    gateway = telemetry.instrument_gateway(LLMGateway(provider, budget_usd=...))

    # graph v1 düğümleri (Oğuz): her düğüm = span (Send kopyaları dahil)
    graph.add_node("planner", telemetry.traced_node("planner", planner_node))

    # job sonu (Muhammed): trace çıktısı + maliyet metriği
    telemetry.finish_job(job, final_state)

Sprint 4 (S4-FU-3): SENTRY_DSN varsa hata takibi bu paket import edilirken açılır
(``errors.init_error_tracking``); kod tarafında çağrı gerekmez.
"""

from app.telemetry import metrics
from app.telemetry.context import (
    bind_job,
    current_job_id,
    current_trace_id,
    structlog_trace_processor,
)
from app.telemetry.errors import error_tracking_enabled, init_error_tracking
from app.telemetry.hooks import LLMCallEvent, agent_step, job_trace, on_llm_call
from app.telemetry.llm import TracedProvider, current_llm_role, instrument_gateway, llm_role
from app.telemetry.nodes import (
    finish_job,
    summarize_final,
    summarize_state,
    summarize_update,
    traced_node,
)
from app.telemetry.tracing import NoopTracer, Tracer, get_tracer, init_telemetry, set_tracer

# FastAPI uygulaması kurulmadan önce (app.main modül seviyesinde kurar); DSN yoksa no-op.
init_error_tracking()

__all__ = [
    "LLMCallEvent",
    "NoopTracer",
    "TracedProvider",
    "Tracer",
    "agent_step",
    "bind_job",
    "current_job_id",
    "current_llm_role",
    "current_trace_id",
    "error_tracking_enabled",
    "finish_job",
    "get_tracer",
    "init_error_tracking",
    "init_telemetry",
    "instrument_gateway",
    "job_trace",
    "llm_role",
    "metrics",
    "on_llm_call",
    "set_tracer",
    "structlog_trace_processor",
    "summarize_final",
    "summarize_state",
    "summarize_update",
    "traced_node",
]
