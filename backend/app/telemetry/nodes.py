"""Graph düğümleri için span sarmalayıcısı ve özetleyiciler (S2-FU-2).

Graph v1'de (Oğuz, S2-OG-4) her düğüm tek satırla span olur:

    graph.add_node("planner", telemetry.traced_node("planner", planner_node))
    graph.add_node("searcher", telemetry.traced_node("searcher", searcher_node))  # Send ile N kopya

Paralel Searcher'lar (Send) ayrı asyncio görevlerinde koşar; span bağlamı contextvar ile
taşındığı için her kopya kendi span'ini açar ve LLM generation'ları doğru span'e düşer.

Span girdi/çıktısına tam state yazılmaz (kaynak metinleri MB'larca olabilir): sadece
soru, kimlikler, sayılar ve kısa metinler. İhtiyaç olursa input_fn / output_fn verilir.

Job bitince (worker, Muhammed):

    with telemetry.job_trace(job_id=..., user_id=..., question=...) as job:
        final = await run_research(job, ctx)
        telemetry.finish_job(job, final)        # trace çıktısı + maliyet + critic turu
"""

from __future__ import annotations

import functools
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from app.telemetry.hooks import agent_step
from app.telemetry.tracing import SpanHandle

log = logging.getLogger(__name__)

_TEXT_KEYS = ("question", "text", "query", "title", "url", "id", "sub_question_id", "verdict")
_MAX_TEXT = 300
_MAX_MODEL_JSON = 600


def _short(value: str, limit: int = _MAX_TEXT) -> str:
    return value if len(value) <= limit else f"{value[:limit]}…"


def _summarize_value(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return _short(value)
    if isinstance(value, list | tuple):
        return {"count": len(value)}
    if hasattr(value, "model_dump"):
        try:
            dumped = value.model_dump(mode="json")
        except Exception:
            return type(value).__name__
        raw = json.dumps(dumped, ensure_ascii=False, default=str)
        if len(raw) <= _MAX_MODEL_JSON:
            return dumped
        picked = {k: _summarize_value(dumped[k]) for k in _TEXT_KEYS if k in dumped}
        return {"type": type(value).__name__, **picked}
    if isinstance(value, Mapping):
        return {"keys": sorted(str(k) for k in value)[:20]}
    return type(value).__name__


def summarize_state(state: Any) -> Any:
    """Düğüm girdisi: tam ResearchState veya Send ile gelen küçük payload."""
    if not isinstance(state, Mapping):
        return _summarize_value(state)
    out: dict[str, Any] = {}
    for key, value in state.items():
        if key in {"user_id", "params", "cost"}:
            continue
        if isinstance(value, list | tuple) and not value:
            continue
        if value is None:
            continue
        out[str(key)] = _summarize_value(value)
    return out


def summarize_update(update: Any) -> Any:
    """Düğüm çıktısı (kısmi state güncellemesi)."""
    if isinstance(update, Mapping) and "cost" in update:
        cost = update["cost"]
        rest = {k: v for k, v in update.items() if k != "cost"}
        out = summarize_state(rest)
        if isinstance(out, dict):
            out["cost_usd"] = round(float(getattr(cost, "total_usd", 0.0) or 0.0), 6)
        return out
    return summarize_state(update)


def _safe(fn: Callable[[Any], Any], value: Any) -> Any:
    try:
        return fn(value)
    except Exception:
        log.warning("telemetry summarizer failed", exc_info=True)
        return None


def traced_node[F: Callable[..., Awaitable[Any]]](
    agent: str,
    fn: F,
    *,
    input_fn: Callable[[Any], Any] = summarize_state,
    output_fn: Callable[[Any], Any] = summarize_update,
    metadata: dict[str, Any] | None = None,
) -> F:
    """`async def node(state, ...)` → aynı imzalı, span açan düğüm.

    Hata: span ERROR ile kapanır, ajan hata metriği artar, hata aynen yükselir."""

    @functools.wraps(fn)
    async def wrapper(state: Any, *args: Any, **kwargs: Any) -> Any:
        async with agent_step(agent, input=_safe(input_fn, state), metadata=metadata) as span:
            update = await fn(state, *args, **kwargs)
            span.update(output=_safe(output_fn, update))
            return update

    return wrapper  # type: ignore[return-value]


def summarize_final(final: Mapping[str, Any]) -> dict[str, Any]:
    """Job sonu özet: trace çıktısı ve Langfuse'ta filtrelenebilir metadata."""
    report = final.get("report")
    sources = list(final.get("sources") or [])
    cost = final.get("cost")
    return {
        "report_chars": len(getattr(report, "markdown", "") or ""),
        "partial": bool(getattr(report, "partial", False)),
        "citations": len(getattr(report, "citations", []) or []),
        "sources": len(sources),
        "inaccessible_sources": sum(1 for s in sources if not getattr(s, "accessible", True)),
        "evidence": len(final.get("evidence") or []),
        "errors": len(final.get("errors") or []),
        "critic_rounds": int(final.get("critic_rounds") or 0),
        "cost_usd": round(float(getattr(cost, "total_usd", 0.0) or 0.0), 6),
        "total_tokens": int(getattr(cost, "total_tokens", 0) or 0),
    }


def finish_job(handle: SpanHandle, final: Mapping[str, Any], *, status: str = "completed") -> None:
    """job_trace handle'ına sonucu yazar; maliyet ve critic turu metriklere de akar."""
    summary = _safe(summarize_final, final) or {}
    report = final.get("report")
    summary_text = getattr(report, "summary", "") or ""
    handle.update(
        output={"summary": _short(summary_text, 1000), **summary},
        metadata={
            "status": status,
            "partial": bool(summary.get("partial")),
            "cost_usd": summary.get("cost_usd", 0.0),
            "critic_rounds": summary.get("critic_rounds"),
        },
    )
