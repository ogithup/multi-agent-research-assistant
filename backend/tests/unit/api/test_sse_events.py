"""Unit tests for SSE event bridge, Redis Pub/Sub and Last-Event-ID replay (S2-MU-2)."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import httpx
from fastapi import FastAPI

from app.db.session import Database
from app.models import JobEvent
from app.schemas.research import ResearchCreate
from app.services import research_service
from app.services.fake_runner import run_research as fake_run_research
from app.services.users import get_or_create_user
from app.workers.publisher import RedisEventPublisher, channel_for_job, persist_and_publish_event


class _FakePubSub:
    def __init__(self, redis: _FakeRedisPubSub) -> None:
        self._redis = redis
        self._channels: set[str] = set()
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    async def subscribe(self, channel: str) -> None:
        self._channels.add(channel)
        self._redis.subscribers.setdefault(channel, []).append(self._queue)

    async def unsubscribe(self, channel: str) -> None:
        self._channels.discard(channel)
        subs = self._redis.subscribers.get(channel, [])
        if self._queue in subs:
            subs.remove(self._queue)

    async def get_message(
        self,
        *,
        ignore_subscribe_messages: bool = True,
        timeout: float = 0.5,  # noqa: ASYNC109
    ) -> dict[str, Any] | None:
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=min(timeout, 0.05))
        except TimeoutError:
            return None

    async def aclose(self) -> None:
        for ch in list(self._channels):
            await self.unsubscribe(ch)


class _FakeRedisPubSub:
    def __init__(self) -> None:
        self.subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}
        self.published: list[tuple[str, str]] = []

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self)

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        queues = self.subscribers.get(channel, [])
        for q in queues:
            await q.put({"type": "message", "channel": channel, "data": message})
        return len(queues)


def _parse_sse_frames(raw_text: str) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    for line in raw_text.splitlines():
        if not line:
            if "data" in current:
                frames.append(current)
            current = {}
            continue
        if line.startswith(":"):
            continue
        key, _, value = line.partition(":")
        value = value.lstrip(" ")
        if key == "data":
            current["data"] = json.loads(value)
        else:
            current[key] = value
    if "data" in current:
        frames.append(current)
    return frames


async def _seed_job(database: Database) -> uuid.UUID:
    async with database.session() as session:
        user = await get_or_create_user(session, "dev@mara.local")
        job = await research_service.create_job(
            session,
            user,
            ResearchCreate(question="Compare EdgeFace and GhostFaceNet on mobile devices."),
        )
        return job.id


async def test_persist_and_publish_writes_db_and_redis(database: Database) -> None:
    job_id = await _seed_job(database)
    fake_redis = _FakeRedisPubSub()
    publisher = RedisEventPublisher(fake_redis)

    event_id = await persist_and_publish_event(
        database,
        job_id,
        "agent_started",
        {"agent": "planner", "ts": 100.0},
        publisher=publisher,
    )
    assert event_id is not None
    assert len(fake_redis.published) == 1
    channel, raw = fake_redis.published[0]
    assert channel == channel_for_job(job_id)
    decoded = json.loads(raw)
    assert decoded["id"] == event_id
    assert decoded["type"] == "agent_started"
    assert decoded["payload"]["agent"] == "planner"


async def test_sse_stream_live_events_until_completed(
    app: FastAPI, client: httpx.AsyncClient, database: Database
) -> None:
    fake_redis = _FakeRedisPubSub()
    app.state.redis = fake_redis
    app.state.runner = fake_run_research

    created = await client.post(
        "/api/v1/research",
        json={"question": "Compare EdgeFace and GhostFaceNet on mobile devices."},
    )
    assert created.status_code == 202
    job_id = created.json()["job_id"]

    async with client.stream("GET", f"/api/v1/research/{job_id}/events") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        body = (await response.aread()).decode("utf-8")

    frames = _parse_sse_frames(body)
    event_types = [f["event"] for f in frames]
    assert event_types[0] == "agent_started"
    assert "source_found" in event_types
    assert event_types[-1] == "completed"
    ids = [int(f["id"]) for f in frames]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


async def test_sse_last_event_id_replays_only_missed_events(
    client: httpx.AsyncClient, database: Database
) -> None:
    job_id = await _seed_job(database)

    async with database.session() as session:
        e1 = JobEvent(job_id=job_id, type="agent_started", payload={"agent": "planner", "ts": 1.0})
        e2 = JobEvent(
            job_id=job_id,
            type="source_found",
            payload={
                "source_id": "s1",
                "title": "EdgeFace",
                "url": "https://arxiv.org/abs/2307.01838",
            },
        )
        e3 = JobEvent(
            job_id=job_id,
            type="completed",
            payload={"report_id": str(uuid.uuid4()), "total_cost_usd": 0.12},
        )
        session.add_all([e1, e2, e3])
        await session.flush()
        first_id = int(e1.id)
        second_id = int(e2.id)
        third_id = int(e3.id)

    async with client.stream(
        "GET",
        f"/api/v1/research/{job_id}/events",
        headers={"Last-Event-ID": str(first_id)},
    ) as response:
        assert response.status_code == 200
        body = (await response.aread()).decode("utf-8")

    frames = _parse_sse_frames(body)
    assert [int(f["id"]) for f in frames] == [second_id, third_id]
    assert [f["event"] for f in frames] == ["source_found", "completed"]


async def test_sse_unknown_job_returns_404(client: httpx.AsyncClient) -> None:
    response = await client.get(f"/api/v1/research/{uuid.uuid4()}/events")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
