"""Diğer modüllerin çağırdığı üst seviye kancalar: trace + metrik birlikte."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.telemetry import context
from app.telemetry.tracing import SpanHandle, get_tracer

_current_span: ContextVar[SpanHandle | None] = ContextVar("current_span", default=None)


def _metrics() -> Any:
    # prometheus_client yoksa (ör. minimal test ortamı) metrikler sessizce atlanır.
    try:
        from app.telemetry import metrics
    except ImportError:  # pragma: no cover
        return None
    return metrics


@contextmanager
def job_trace(
    *,
    job_id: str,
    user_id: str | None,
    question: str,
    depth: str = "standard",
    metadata: dict[str, Any] | None = None,
    record_metrics: bool = True,
) -> Iterator[SpanHandle]:
    """Bir job'un tamamı. Çıkışta job metriklerini yazar ve trace'i flush eder.
    Durum/maliyet için: `handle.update(output=..., metadata={"status":..., "cost_usd":...})`.

    `record_metrics=False`: job metriklerini (çalışan/biten job, süre, maliyet) çağıran
    zaten kendisi yazıyorsa (job_service) çift sayımı önler; trace yine açılır."""
    tracer = get_tracer()
    m = _metrics() if record_metrics else None
    start = time.monotonic()
    result: dict[str, Any] = {"status": "completed", "cost_usd": 0.0, "critic_rounds": None}
    with context.bind_job(job_id, user_id) as trace_id:
        handle = tracer.start_trace(
            trace_id=trace_id,
            name="research",
            user_id=user_id,
            input={"question": question},
            metadata={"depth": depth, **(metadata or {})},
        )
        wrapped = _ResultCapturingHandle(handle, result)
        token = _current_span.set(None)
        if m:
            m.JOBS_RUNNING.inc()
        try:
            yield wrapped
        except BaseException as exc:
            result["status"] = "cancelled" if _is_cancel(exc) else "failed"
            handle.update(metadata={"status": result["status"], "error": repr(exc)})
            raise
        finally:
            _current_span.reset(token)
            if m:
                m.JOBS_RUNNING.dec()
                m.observe_job(
                    status=result["status"],
                    depth=depth,
                    duration_s=time.monotonic() - start,
                    cost_usd=float(result["cost_usd"] or 0.0),
                    critic_rounds=result["critic_rounds"],
                )
            tracer.flush()


def _is_cancel(exc: BaseException) -> bool:
    import asyncio

    return isinstance(exc, asyncio.CancelledError)


class _ResultCapturingHandle:
    """update(metadata={status,cost_usd,critic_rounds}) değerlerini metriklere de taşır."""

    def __init__(self, inner: SpanHandle, result: dict[str, Any]) -> None:
        self._inner, self._result = inner, result

    def update(self, **kwargs: Any) -> None:
        md = kwargs.get("metadata") or {}
        for k in ("status", "cost_usd", "critic_rounds"):
            if k in md:
                self._result[k] = md[k]
        self._inner.update(**kwargs)

    def end(self, **kwargs: Any) -> None:
        self._inner.end(**kwargs)


@asynccontextmanager
async def agent_step(
    agent: str,
    *,
    input: Any = None,
    metadata: dict[str, Any] | None = None,
) -> AsyncIterator[SpanHandle]:
    """Bir ajan düğümü = bir span. Hata olursa span ERROR ile kapanır, hata yükselir."""
    tracer = get_tracer()
    m = _metrics()
    trace_id = context.current_trace_id() or "no-trace"
    span = tracer.start_span(
        trace_id=trace_id,
        parent=_current_span.get(),
        name=agent,
        input=input,
        metadata=metadata or {},
    )
    token = _current_span.set(span)
    start = time.monotonic()
    try:
        yield span
    except BaseException as exc:
        code = getattr(exc, "error_code", type(exc).__name__)
        if m:
            m.AGENT_ERRORS.labels(agent=agent, error_code=str(code)).inc()
        span.end(level="ERROR", status_message=f"{code}: {exc}")
        raise
    else:
        span.end()
    finally:
        _current_span.reset(token)
        if m:
            m.AGENT_DURATION.labels(agent=agent).observe(time.monotonic() - start)


@dataclass(slots=True)
class LLMCallEvent:
    """LLM gateway her çağrı sonunda bunu doldurur (başarılı veya hatalı)."""

    role: str  # planner | searcher | reader | analyst | critic | writer
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    input: Any = None  # mesajlar (Langfuse'a gider; gizli veri koymayın)
    output: Any = None
    cached_tokens: int = 0
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    end_time: datetime = field(default_factory=lambda: datetime.now(UTC))


def on_llm_call(evt: LLMCallEvent) -> None:
    tracer = get_tracer()
    start_time = evt.end_time - timedelta(milliseconds=evt.latency_ms)
    tracer.generation(
        trace_id=context.current_trace_id() or "no-trace",
        parent=_current_span.get(),
        name=f"llm.{evt.role}",
        model=evt.model,
        input=evt.input,
        output=evt.output,
        usage={
            "input": evt.input_tokens,
            "output": evt.output_tokens,
            "total": evt.input_tokens + evt.output_tokens,
            "unit": "TOKENS",
            "total_cost": evt.cost_usd,
        },
        metadata={"role": evt.role, "cached_tokens": evt.cached_tokens, **evt.metadata},
        start_time=start_time,
        end_time=evt.end_time,
        error=evt.error,
    )
    m = _metrics()
    if m:
        m.record_llm_usage(
            role=evt.role,
            model=evt.model,
            input_tokens=evt.input_tokens,
            output_tokens=evt.output_tokens,
            cost_usd=evt.cost_usd,
            latency_s=evt.latency_ms / 1000,
            error=evt.error is not None,
        )
