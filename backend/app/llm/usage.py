"""Per-step token/cost accounting.

The gateway keeps one ledger per job, which cannot tell parallel agents apart. A
usage scope collects only the calls made inside it: asyncio tasks copy the context,
so concurrent Searchers each see their own totals.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from app.orchestrator.contracts import CostEntry


@dataclass
class Usage:
    tokens: int = 0
    cost_usd: float = 0.0


_current: ContextVar[Usage | None] = ContextVar("llm_usage", default=None)


@contextmanager
def usage_scope() -> Iterator[Usage]:
    usage = Usage()
    token = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)


def record_usage(entry: CostEntry) -> None:
    usage = _current.get()
    if usage is not None:
        usage.tokens += entry.input_tokens + entry.output_tokens
        usage.cost_usd += entry.cost_usd
