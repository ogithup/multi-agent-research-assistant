"""S4-MU-3: GET/DELETE /me (KVKK erasure), security headers and CORS."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.session import Database
from app.main import create_app
from app.models import JobEvent, Report, ResearchJob, Source, Upload, User
from app.services.fake_runner import run_research as fake_run_research
from app.services.storage import InMemoryStorage

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class FakeQueue:
    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> None:
        return None


@pytest.fixture
def uploads() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture
def exports() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture
def app(app: FastAPI, uploads: InMemoryStorage, exports: InMemoryStorage) -> FastAPI:
    app.state.runner = fake_run_research
    app.state.storage = uploads
    app.state.export_storage = exports
    return app


async def _account(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    r = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": "sifre-123456"}
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _finished_report(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    job = await client.post(
        "/api/v1/research", json={"question": "Silinecek kullanıcının sorusu"}, headers=headers
    )
    job_id = job.json()["job_id"]
    for _ in range(200):
        st = (await client.get(f"/api/v1/research/{job_id}", headers=headers)).json()
        if st["status"] == "completed":
            return str(st["report_id"])
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _counts(database: Database, user_id: Any) -> dict[str, int]:
    async with database.session() as s:
        return {
            "users": await s.scalar(select(func.count()).where(User.id == user_id)) or 0,
            "jobs": await s.scalar(
                select(func.count()).select_from(ResearchJob).where(ResearchJob.user_id == user_id)
            )
            or 0,
            "uploads": await s.scalar(
                select(func.count()).select_from(Upload).where(Upload.user_id == user_id)
            )
            or 0,
        }


async def test_get_me(client: httpx.AsyncClient) -> None:
    headers = await _account(client, "Ada@Example.com")
    me = (await client.get("/api/v1/me", headers=headers)).json()
    assert me["email"] == "ada@example.com"
    assert me["quota"] == 20 and me["memory_on"] is True
    assert "password_hash" not in me
    # Without a token (AUTH_REQUIRED off) it is the developer account.
    assert (await client.get("/api/v1/me")).json()["email"] == "dev@mara.local"


async def test_delete_me_erases_everything_of_that_user_only(
    app: FastAPI,
    client: httpx.AsyncClient,
    database: Database,
    uploads: InMemoryStorage,
    exports: InMemoryStorage,
) -> None:
    ada = await _account(client, "ada@example.com")
    bob = await _account(client, "bob@example.com")
    ada_report = await _finished_report(client, ada)
    bob_report = await _finished_report(client, bob)
    for headers, report in ((ada, ada_report), (bob, bob_report)):
        assert (
            await client.get(f"/api/v1/reports/{report}/export?format=md", headers=headers)
        ).status_code == 200
    app.state.arq_pool = FakeQueue()  # uploads queue indexing; research runs in-process
    up = await client.post(
        "/api/v1/uploads", files={"file": ("a.pdf", PDF, "application/pdf")}, headers=ada
    )
    assert up.status_code == 201, up.text
    app.state.arq_pool = None
    ada_id = (await client.get("/api/v1/me", headers=ada)).json()["id"]
    ada_uuid = uuid.UUID(ada_id)
    assert await _counts(database, ada_uuid) == {"users": 1, "jobs": 1, "uploads": 1}
    assert len(uploads.objects) == 1 and len(exports.objects) == 2

    r = await client.delete("/api/v1/me", headers=ada)
    assert r.status_code == 204
    assert r.headers["cache-control"] == "no-store"

    assert await _counts(database, ada_uuid) == {"users": 0, "jobs": 0, "uploads": 0}
    async with database.session() as s:
        assert await s.scalar(select(Report).where(Report.id == uuid.UUID(ada_report))) is None
        assert await s.scalar(select(func.count()).select_from(JobEvent)) > 0  # Bob's remain
        upload_sources = await s.scalar(
            select(func.count()).select_from(Source).where(Source.type == "upload")
        )
    assert upload_sources == 0
    assert uploads.objects == {}
    assert len(exports.objects) == 1 and next(iter(exports.objects)).startswith(
        (await client.get("/api/v1/me", headers=bob)).json()["id"]
    )
    # The old token no longer works; Bob is untouched.
    assert (await client.get("/api/v1/me", headers=ada)).status_code == 401
    assert (await client.get(f"/api/v1/reports/{bob_report}", headers=bob)).status_code == 200
    login = await client.post(
        "/api/v1/auth/login", json={"email": "ada@example.com", "password": "sifre-123456"}
    )
    assert login.status_code == 401


async def test_delete_me_needs_a_real_token(client: httpx.AsyncClient, database: Database) -> None:
    await client.get("/api/v1/me")  # creates the dev user
    r = await client.delete("/api/v1/me")
    assert r.status_code == 401
    async with database.session() as s:
        assert await s.scalar(select(User).where(User.email == "dev@mara.local")) is not None
    # A token in the query string (SSE convenience) is not enough for deletion.
    headers = await _account(client, "eve@example.com")
    token = headers["Authorization"].split()[1]
    assert (await client.delete("/api/v1/me", params={"access_token": token})).status_code == 401


async def test_security_headers(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert "strict-transport-security" not in r.headers  # only behind TLS (staging/prod)
    docs = await client.get("/docs")
    assert "content-security-policy" not in docs.headers  # Swagger UI needs its CDN scripts
    auth = await client.post(
        "/api/v1/auth/register", json={"email": "c@example.com", "password": "sifre-123456"}
    )
    assert auth.headers["cache-control"] == "no-store"


async def test_hsts_in_production(database: Database) -> None:
    settings = Settings(
        ENV="prod",
        JWT_SECRET="x" * 40,
        CORS_ORIGINS=["https://mara.example"],
        RATE_LIMIT_STORAGE_URL="memory://",
        LOG_JSON=False,
        _env_file=None,
    )
    application = create_app(settings)
    application.state.db = database
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="https://test") as c:
        r = await c.get("/api/v1/health")
        docs = await c.get("/docs")
    assert r.headers["strict-transport-security"].startswith("max-age=31536000")
    assert docs.status_code == 404  # no Swagger UI in prod (ASVS 4.3.1)


async def test_cors_is_strict(client: httpx.AsyncClient) -> None:
    allowed = await client.options(
        "/api/v1/reports",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-credentials" not in allowed.headers
    evil = await client.options(
        "/api/v1/reports",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert evil.status_code == 400
    assert "access-control-allow-origin" not in evil.headers
    odd = await client.options(
        "/api/v1/reports",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-evil",
        },
    )
    assert odd.status_code == 400


def test_wildcard_cors_rejected_in_production() -> None:
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(ENV="prod", JWT_SECRET="x" * 40, CORS_ORIGINS=["*"], _env_file=None)
