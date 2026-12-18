"""Tracer soyutlaması: Langfuse (v2 SDK) veya no-op.

Hiyerarşi (NFR-14): job = trace → ajan = span → LLM çağrısı = generation.
Langfuse erişilemezse ya da anahtar yoksa NoopTracer devreye girer.
"""

from __future__ import annotations

import logging
import os
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Protocol

log = logging.getLogger(__name__)


class SpanHandle(Protocol):
    def update(self, **kwargs: Any) -> None: ...
    def end(self, **kwargs: Any) -> None: ...


class Tracer(Protocol):
    def start_trace(
        self, *, trace_id: str, name: str, user_id: str | None, input: Any, metadata: dict[str, Any]
    ) -> SpanHandle: ...

    def start_span(
        self,
        *,
        trace_id: str,
        parent: SpanHandle | None,
        name: str,
        input: Any,
        metadata: dict[str, Any],
    ) -> SpanHandle: ...

    def generation(
        self,
        *,
        trace_id: str,
        parent: SpanHandle | None,
        name: str,
        model: str,
        input: Any,
        output: Any,
        usage: dict[str, Any],
        metadata: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        error: str | None,
    ) -> None: ...

    def flush(self) -> None: ...


class _NoopHandle:
    def update(self, **kwargs: Any) -> None:
        return None

    def end(self, **kwargs: Any) -> None:
        return None


class NoopTracer:
    """Telemetri kapalıyken (testler, CI, anahtar yok)."""

    def start_trace(self, **_: Any) -> SpanHandle:
        return _NoopHandle()

    def start_span(self, **_: Any) -> SpanHandle:
        return _NoopHandle()

    def generation(self, **_: Any) -> None:
        return None

    def flush(self) -> None:
        return None


class _SafeHandle:
    """Langfuse nesnesini sarar; SDK hatası job'u düşürmez."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    def update(self, **kwargs: Any) -> None:
        _safe(self.inner.update, **kwargs)

    def end(self, **kwargs: Any) -> None:
        _safe(self.inner.end, **kwargs)


def _safe(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except Exception:  # telemetri asla job'u bozmaz
        log.warning("telemetry call failed", exc_info=True)
        return None


class LangfuseTracer:
    def __init__(self, client: Any) -> None:
        self._client = client

    def start_trace(
        self, *, trace_id: str, name: str, user_id: str | None, input: Any, metadata: dict[str, Any]
    ) -> SpanHandle:
        t = _safe(
            self._client.trace,
            id=trace_id,
            name=name,
            user_id=user_id,
            input=input,
            metadata=metadata,
        )
        return _TraceHandle(t) if t is not None else _NoopHandle()

    def start_span(
        self,
        *,
        trace_id: str,
        parent: SpanHandle | None,
        name: str,
        input: Any,
        metadata: dict[str, Any],
    ) -> SpanHandle:
        kwargs: dict[str, Any] = {
            "trace_id": trace_id,
            "name": name,
            "input": input,
            "metadata": metadata,
        }
        if isinstance(parent, _SafeHandle) and not isinstance(parent, _TraceHandle):
            pid = getattr(parent.inner, "id", None)
            if pid:
                kwargs["parent_observation_id"] = pid
        s = _safe(self._client.span, **kwargs)
        return _SafeHandle(s) if s is not None else _NoopHandle()

    def generation(
        self,
        *,
        trace_id: str,
        parent: SpanHandle | None,
        name: str,
        model: str,
        input: Any,
        output: Any,
        usage: dict[str, Any],
        metadata: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        error: str | None,
    ) -> None:
        kwargs: dict[str, Any] = {
            "trace_id": trace_id,
            "name": name,
            "model": model,
            "input": input,
            "output": output,
            "usage": usage,
            "metadata": metadata,
            "start_time": start_time,
            "end_time": end_time,
        }
        if error:
            kwargs.update(level="ERROR", status_message=error)
        if isinstance(parent, _SafeHandle) and not isinstance(parent, _TraceHandle):
            pid = getattr(parent.inner, "id", None)
            if pid:
                kwargs["parent_observation_id"] = pid
        _safe(self._client.generation, **kwargs)

    def flush(self) -> None:
        _safe(self._client.flush)


class _TraceHandle(_SafeHandle):
    """Trace'in `end`'i yok; çıktı update ile yazılır."""

    def end(self, **kwargs: Any) -> None:
        if kwargs:
            _safe(self.inner.update, **kwargs)


# ---------------- global tracer ----------------
_tracer: ContextVar[Tracer | None] = ContextVar("tracer", default=None)
_global: Tracer = NoopTracer()


def _env_bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None else v.strip().lower() in {"1", "true", "yes", "on"}


def init_telemetry(
    *,
    enabled: bool | None = None,
    host: str | None = None,
    public_key: str | None = None,
    secret_key: str | None = None,
    release: str | None = None,
) -> Tracer:
    """Uygulama/worker başlangıcında bir kez çağrılır. Parametre verilmezse env'den okur."""
    global _global
    from app.telemetry.errors import init_error_tracking

    init_error_tracking(release=release)  # SENTRY_DSN yoksa no-op; Langfuse'dan bağımsız
    enabled = _env_bool("TELEMETRY_ENABLED", True) if enabled is None else enabled
    public_key = public_key or os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = secret_key or os.getenv("LANGFUSE_SECRET_KEY")
    host = host or os.getenv("LANGFUSE_HOST")
    if not (enabled and public_key and secret_key):
        _global = NoopTracer()
        return _global
    try:
        from langfuse import Langfuse

        client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host,
            release=release or os.getenv("APP_RELEASE"),
        )
        _global = LangfuseTracer(client)
    except Exception:
        log.warning("Langfuse başlatılamadı, NoopTracer kullanılıyor", exc_info=True)
        _global = NoopTracer()
    return _global


def get_tracer() -> Tracer:
    return _tracer.get() or _global


def set_tracer(tracer: Tracer | None) -> None:
    """Testlerde sahte tracer enjekte etmek için."""
    global _global
    _global = tracer or NoopTracer()
