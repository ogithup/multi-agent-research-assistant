"""Altyapı duman testleri: Postgres (pgvector, pg_trgm), Alembic, Redis Pub/Sub."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.orchestrator.contracts import AgentEvent
from tests.integration.conftest import BACKEND, run_alembic


async def test_pgvector_and_trgm_available(db_engine: Any) -> None:
    from sqlalchemy import text

    async with db_engine.connect() as conn:
        exts = set((await conn.execute(text("SELECT extname FROM pg_extension"))).scalars().all())
        assert {"vector", "pg_trgm"} <= exts
        dist = (await conn.execute(text("SELECT '[1,0,0]'::vector <-> '[0,1,0]'::vector"))).scalar()
        assert dist == pytest.approx(2**0.5)


def test_alembic_migrations_apply_cleanly(postgres: Any) -> None:
    """Muhammed'in migration'ları boş DB'ye upgrade → downgrade → upgrade edilebiliyor mu?

    Ayrı `mara_alembic` DB'sinde koşar; diğer testlerin şemasına dokunmaz."""
    if not (BACKEND / "alembic.ini").exists():
        pytest.skip("alembic.ini yok")
    url = postgres.url(db="mara_alembic")
    for args in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"]):
        proc = run_alembic(url, *args)
        assert proc.returncode == 0, f"alembic {' '.join(args)}:\n{proc.stderr[-2000:]}"
    heads = run_alembic(url, "heads")
    assert heads.stdout.count("(head)") == 1, f"birden fazla head:\n{heads.stdout}"


async def test_redis_pubsub_carries_agent_events(redis_client: Any) -> None:
    """SSE köprüsünün (S2-MU-2) dayandığı yol: worker publish → API subscribe, sıra korunur."""
    channel = "job:it-1:events"
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(channel)
    await pubsub.get_message(timeout=1)  # subscribe onayı

    sent = [
        AgentEvent(type="agent_started", data={"agent": "planner"}),
        AgentEvent(type="source_found", data={"source_id": "s1", "title": "EdgeFace ü-ş-ğ"}),
        AgentEvent(type="completed", data={"total_cost_usd": 0.12}),
    ]
    for e in sent:
        await redis_client.publish(channel, e.model_dump_json())

    got: list[AgentEvent] = []
    async with asyncio.timeout(5):
        while len(got) < len(sent):
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1)
            if msg:
                got.append(AgentEvent.model_validate_json(msg["data"]))
    await pubsub.aclose()
    assert got == sent
