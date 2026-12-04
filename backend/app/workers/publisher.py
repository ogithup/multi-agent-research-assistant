"""Event persistence + Redis Pub/Sub bridge for SSE streaming (S2-MU-2, FR-15, NFR-03).

Every pipeline event is first written to ``job_events`` so PostgreSQL assigns the
authoritative sequential ``id`` (used as SSE ``Last-Event-ID``), and then published
to Redis Pub/Sub channel ``mara:job_events:{job_id}`` for sub-second delivery.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Protocol

import structlog
from fastapi.encoders import jsonable_encoder

from app.db.session import Database
from app.models import JobEvent

logger = structlog.get_logger(__name__)

JOB_EVENTS_CHANNEL = "mara:job_events:{job_id}"


def channel_for_job(job_id: uuid.UUID | str) -> str:
    return JOB_EVENTS_CHANNEL.format(job_id=job_id)


class EventPublisher(Protocol):
    async def publish(
        self,
        job_id: uuid.UUID | str,
        *,
        event_id: int,
        event_type: str,
        payload: dict[str, Any],
    ) -> None: ...


class RedisEventPublisher:
    """Publishes persisted ``JobEvent`` records to Redis Pub/Sub (best-effort)."""

    def __init__(self, redis: Any) -> None:
        self._redis = redis

    async def publish(
        self,
        job_id: uuid.UUID | str,
        *,
        event_id: int,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        message = json.dumps(
            {"id": event_id, "type": event_type, "payload": payload},
            separators=(",", ":"),
        )
        try:
            await self._redis.publish(channel_for_job(job_id), message)
        except Exception:
            # Pub/Sub is an optimization; DB persistence guarantees Last-Event-ID replay.
            logger.warning(
                "job_event_publish_failed",
                job_id=str(job_id),
                event_id=event_id,
                event_type=event_type,
                exc_info=True,
            )


async def persist_and_publish_event(
    db: Database,
    job_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
    *,
    publisher: EventPublisher | None = None,
) -> int | None:
    """Write a ``JobEvent`` row to DB and broadcast it via ``publisher``."""
    encoded: dict[str, Any] = jsonable_encoder(payload)
    try:
        async with db.session() as session:
            row = JobEvent(job_id=job_id, type=event_type, payload=encoded)
            session.add(row)
            await session.flush()
            event_id = int(row.id)
    except Exception:
        logger.warning(
            "job_event_write_failed",
            job_id=str(job_id),
            event_type=event_type,
            exc_info=True,
        )
        return None

    if publisher is not None:
        await publisher.publish(job_id, event_id=event_id, event_type=event_type, payload=encoded)
    return event_id
