"""Job / trace bağlamı (contextvars).

asyncio görevleri oluşturuldukları andaki bağlamı kopyalar; böylece paralel
Searcher'lar (Send / gather) kendi span'lerini birbirine karıştırmadan taşır.
NFR-14: her log satırında job_id ve trace_id.
"""

from __future__ import annotations

from collections.abc import Iterator, MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_job_id: ContextVar[str | None] = ContextVar("job_id", default=None)
_user_id: ContextVar[str | None] = ContextVar("user_id", default=None)
_trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)


def current_job_id() -> str | None:
    return _job_id.get()


def current_user_id() -> str | None:
    return _user_id.get()


def current_trace_id() -> str | None:
    return _trace_id.get()


@contextmanager
def bind_job(job_id: str, user_id: str | None = None, trace_id: str | None = None) -> Iterator[str]:
    """Blok boyunca job bağlamını ayarla. trace_id verilmezse job_id kullanılır
    (bir job = bir trace; Langfuse'ta job_id ile doğrudan aranabilir)."""
    tid = trace_id or job_id
    tokens = (_job_id.set(job_id), _user_id.set(user_id), _trace_id.set(tid))
    try:
        yield tid
    finally:
        _trace_id.reset(tokens[2])
        _user_id.reset(tokens[1])
        _job_id.reset(tokens[0])


def structlog_trace_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog işlemcisi — core/logging.py (Muhammed) processor listesine eklenir."""
    if (jid := _job_id.get()) is not None:
        event_dict.setdefault("job_id", jid)
    if (tid := _trace_id.get()) is not None:
        event_dict.setdefault("trace_id", tid)
    return event_dict
