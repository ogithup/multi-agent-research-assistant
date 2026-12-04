"""SSE progress stream (FR-15, NFR-03). Implemented in S2-MU-2.

Event types and payloads are defined in ``app.schemas.events`` and published in
OpenAPI under ``components.schemas`` (``*Event``).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Header, Request
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from app.api.deps import ERROR_RESPONSES, NOT_IMPLEMENTED_RESPONSE, CurrentUser, DbSession
from app.db.session import Database
from app.models import JobEvent, JobStatus, ResearchJob
from app.services import research_service
from app.workers.publisher import channel_for_job

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/research", tags=["research"])

_TERMINAL_EVENT_TYPES = {"completed", "failed", "cancelled"}
_POLL_INTERVAL_S = 0.05
_PUBSUB_TIMEOUT_S = 0.5
_SSE_PING_INTERVAL_S = 15


def _parse_last_event_id(raw: str | None) -> int:
    if not raw:
        return 0
    try:
        parsed = int(raw.strip())
    except ValueError:
        return 0
    return max(parsed, 0)


async def _fetch_events_after(
    db: Database, job_id: uuid.UUID, after_id: int
) -> list[tuple[int, str, dict[str, Any]]]:
    async with db.session() as session:
        rows = await session.scalars(
            select(JobEvent)
            .where(JobEvent.job_id == job_id, JobEvent.id > after_id)
            .order_by(JobEvent.id)
        )
        return [(int(row.id), row.type, dict(row.payload)) for row in rows]


async def _is_job_terminal(db: Database, job_id: uuid.UUID) -> bool:
    async with db.session() as session:
        status_val = await session.scalar(
            select(ResearchJob.status).where(ResearchJob.id == job_id)
        )
        if status_val is None:
            return True
        return JobStatus(status_val).is_terminal


def _format_sse(event_id: int, event_type: str, payload: dict[str, Any]) -> dict[str, str]:
    return {
        "id": str(event_id),
        "event": event_type,
        "data": json.dumps(payload, separators=(",", ":")),
    }


async def _stream_job_events(
    *,
    db: Database,
    job_id: uuid.UUID,
    last_event_id: int,
    redis_client: Any | None,
    request: Request,
) -> AsyncIterator[dict[str, str]]:
    cursor = last_event_id
    pubsub: Any | None = None

    if redis_client is not None:
        try:
            pubsub = redis_client.pubsub()
            await pubsub.subscribe(channel_for_job(job_id))
        except Exception:
            logger.warning("sse_pubsub_subscribe_failed", job_id=str(job_id), exc_info=True)
            if pubsub is not None:
                with contextlib.suppress(Exception):
                    await pubsub.aclose()
            pubsub = None

    try:
        # 1. Replay missed events persisted in PostgreSQL after Last-Event-ID.
        for event_id, event_type, payload in await _fetch_events_after(db, job_id, cursor):
            cursor = event_id
            yield _format_sse(event_id, event_type, payload)
            if event_type in _TERMINAL_EVENT_TYPES:
                return

        if await _is_job_terminal(db, job_id):
            # Drain any final event committed right before terminal status check.
            for event_id, event_type, payload in await _fetch_events_after(db, job_id, cursor):
                cursor = event_id
                yield _format_sse(event_id, event_type, payload)
            return

        # 2. Stream live events via Redis Pub/Sub (or DB polling fallback when Redis is absent).
        while True:
            if await request.is_disconnected():
                return

            if pubsub is not None:
                try:
                    msg = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=_PUBSUB_TIMEOUT_S
                    )
                except Exception:
                    logger.warning("sse_pubsub_read_failed", job_id=str(job_id), exc_info=True)
                    with contextlib.suppress(Exception):
                        await pubsub.aclose()
                    pubsub = None
                    continue

                if msg is not None and msg.get("type") == "message":
                    raw_data = msg.get("data")
                    if isinstance(raw_data, bytes):
                        raw_data = raw_data.decode("utf-8")
                    if isinstance(raw_data, str):
                        try:
                            parsed = json.loads(raw_data)
                            msg_id = int(parsed["id"])
                            msg_type = str(parsed["type"])
                            msg_payload = dict(parsed.get("payload") or {})
                        except (ValueError, KeyError, TypeError):
                            parsed = None
                        if parsed is not None and msg_id > cursor:
                            cursor = msg_id
                            yield _format_sse(msg_id, msg_type, msg_payload)
                            if msg_type in _TERMINAL_EVENT_TYPES:
                                return
                else:
                    # Periodic DB check catches terminal transitions if Pub/Sub missed a publish.
                    for event_id, event_type, payload in await _fetch_events_after(
                        db, job_id, cursor
                    ):
                        cursor = event_id
                        yield _format_sse(event_id, event_type, payload)
                        if event_type in _TERMINAL_EVENT_TYPES:
                            return
                    if await _is_job_terminal(db, job_id):
                        return
            else:
                await asyncio.sleep(_POLL_INTERVAL_S)
                for event_id, event_type, payload in await _fetch_events_after(db, job_id, cursor):
                    cursor = event_id
                    yield _format_sse(event_id, event_type, payload)
                    if event_type in _TERMINAL_EVENT_TYPES:
                        return
                if await _is_job_terminal(db, job_id):
                    return
    finally:
        if pubsub is not None:
            with contextlib.suppress(Exception):
                await pubsub.unsubscribe(channel_for_job(job_id))
            with contextlib.suppress(Exception):
                await pubsub.aclose()


@router.get(
    "/{id}/events",
    summary="Server-Sent Events stream of job progress",
    response_model=None,
    responses={
        200: {
            "description": (
                "text/event-stream. Event names: agent_started, source_found, agent_finished, "
                "critique, report_delta, completed, failed. Each message id is the job_events "
                "sequence; reconnect with Last-Event-ID to replay missed events."
            ),
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        **ERROR_RESPONSES,
        **NOT_IMPLEMENTED_RESPONSE,
    },
)
async def research_events(
    id: uuid.UUID,
    request: Request,
    session: DbSession,
    user: CurrentUser,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> EventSourceResponse:
    # Verify job exists and belongs to current user before opening SSE stream (404 otherwise).
    await research_service.get_job(session, user, id)
    db: Database = request.app.state.db
    redis_client = getattr(request.app.state, "redis", None)
    start_after_id = _parse_last_event_id(last_event_id)

    return EventSourceResponse(
        _stream_job_events(
            db=db,
            job_id=id,
            last_event_id=start_after_id,
            redis_client=redis_client,
            request=request,
        ),
        ping=_SSE_PING_INTERVAL_S,
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
