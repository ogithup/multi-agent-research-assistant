"""Shared test fixtures.

Unit tests run against in-memory SQLite (aiosqlite) so they need no Docker.
Async tests/fixtures run under pytest-asyncio (``asyncio_mode = "auto"`` in pyproject).
PostgreSQL-specific behaviour is covered by Furkan's integration tests
(testcontainers, tests/integration/).
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.pool import StaticPool

import app.models
from app.core.config import Settings
from app.db.base import Base
from app.db.session import Database
from app.main import create_app

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000,http://example.test")
    # Tests poll job status quickly; rate limits are covered by tests/unit/api/test_auth.py.
    return Settings(
        ENV="test", LOG_JSON=False, DATABASE_URL=TEST_DATABASE_URL, RATE_LIMIT_ENABLED=False
    )


@pytest.fixture
async def database() -> AsyncIterator[Database]:
    # aiosqlite is a dev dependency (requested from Furkan); skip instead of failing
    # until it is in uv.lock. Locally: `uv run --with aiosqlite pytest`.
    pytest.importorskip("aiosqlite")
    db = Database(
        TEST_DATABASE_URL,
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield db
    finally:
        await db.dispose()


@pytest.fixture
def app(settings: Settings, database: Database) -> FastAPI:
    application = create_app(settings)
    # httpx.ASGITransport does not run the lifespan, so inject the test database.
    application.state.db = database
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
