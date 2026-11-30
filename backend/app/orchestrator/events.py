"""Progress events (SSE contract, docs section 8.3). Owner: Oguz.

Agents and the graph report progress through these helpers. Emitting is best effort:
a broken event sink must never fail a research job.

    await source_found(ctx, source_id="s1", title="EdgeFace", url="https://...")

    async with agent_step_events(ctx, "searcher", sub_question_id="q2"):
        ...  # agent_started on entry, agent_finished (duration, tokens, cost) on exit
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Protocol

from app.agents.base import AgentContext
from app.llm.usage import Usage, usage_scope
from app.orchestrator.contracts import AgentEvent, SSEEventType

logger = logging.getLogger(__name__)

CANCEL_KEY = "mara:cancel:{job_id}"
CANCEL_TTL_S = 3600


class CancelSignal(Protocol):
    async def is_cancelled(self, job_id: str) -> bool: ...


class RedisCancelSignal:
    """Cancel flag shared by the API (sets it) and the worker (polls it), FR-16.

    Takes a ``redis.asyncio.Redis`` client. The flag expires on its own, so a job
    cancelled twice or never picked up leaves nothing behind.
    """

    def __init__(self, redis: Any) -> None:
        self._redis = redis

    async def request(self, job_id: str) -> None:
        await self._redis.set(CANCEL_KEY.format(job_id=job_id), "1", ex=CANCEL_TTL_S)

    async def is_cancelled(self, job_id: str) -> bool:
        try:
            return bool(await self._redis.exists(CANCEL_KEY.format(job_id=job_id)))
        except Exception:
            # An unreachable Redis must not kill running jobs.
            logger.warning("cancel flag check failed", exc_info=True)
            return False


async def emit(ctx: AgentContext, type_: SSEEventType, /, **data: Any) -> None:
    """Send one event; `ts` is added unless the caller provides it."""
    try:
        await ctx.emit(AgentEvent(type=type_, data={"ts": time.time(), **data}))
    except Exception:
        logger.warning("event emit failed: %s", type_, exc_info=True)


async def source_found(ctx: AgentContext, *, source_id: str, title: str, url: str) -> None:
    await emit(ctx, "source_found", source_id=source_id, title=title, url=url)


@asynccontextmanager
async def agent_step_events(
    ctx: AgentContext, agent: str, *, sub_question_id: str | None = None
) -> AsyncIterator[dict[str, Any]]:
    """Wrap one agent run with agent_started / agent_finished.

    The yielded dict is merged into the agent_finished payload (e.g. ``found=7``).
    On failure agent_finished still fires, with ``error`` set to the exception type,
    and the exception propagates.
    """
    base: dict[str, Any] = {"agent": agent}
    if sub_question_id is not None:
        base["sub_question_id"] = sub_question_id
    await emit(ctx, "agent_started", **base)

    extra: dict[str, Any] = {}
    usage = Usage()
    started = time.monotonic()
    try:
        with usage_scope() as usage:
            yield extra
    except Exception as exc:
        extra["error"] = type(exc).__name__
        raise
    finally:
        await emit(
            ctx,
            "agent_finished",
            **base,
            **extra,
            duration_ms=int((time.monotonic() - started) * 1000),
            tokens=usage.tokens,
            cost_usd=usage.cost_usd,
        )
