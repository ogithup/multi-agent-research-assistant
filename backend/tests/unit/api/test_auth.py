"""S4-MU-1: register / login / refresh, JWT users, AUTH_REQUIRED and rate limits."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.core.config import Settings
from app.core.security import create_token, decode_token, hash_password, verify_password
from app.db.session import Database
from app.main import create_app
from app.models import User
from app.services.fake_runner import run_research as fake_run_research

EMAIL = "Ada@Example.com"
PASSWORD = "dogru-sifre-123"  # gitleaks:allow (test-only password)


@pytest.fixture
def app(app: FastAPI) -> FastAPI:
    app.state.runner = fake_run_research
    return app


async def _register(client: httpx.AsyncClient, email: str = EMAIL) -> dict[str, str]:
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert r.status_code == 201, r.text
    body: dict[str, str] = r.json()
    return body


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_register_returns_tokens_and_stores_argon2_hash(
    client: httpx.AsyncClient, database: Database, settings: Settings
) -> None:
    body = await _register(client)
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == settings.ACCESS_TOKEN_MINUTES * 60
    async with database.session() as s:
        user = await s.scalar(select(User).where(User.email == "ada@example.com"))
    assert user is not None and user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert decode_token(body["access_token"], "access", settings) == user.id


async def test_register_twice_is_conflict(client: httpx.AsyncClient) -> None:
    await _register(client)
    r = await client.post(
        "/api/v1/auth/register", json={"email": "ada@EXAMPLE.com", "password": PASSWORD}
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_TAKEN"


@pytest.mark.parametrize(
    "body",
    [{"email": "not-an-email", "password": PASSWORD}, {"email": EMAIL, "password": "kisa-sifre1"}],
)
async def test_register_validates_input(client: httpx.AsyncClient, body: dict[str, str]) -> None:
    r = await client.post("/api/v1/auth/register", json=body)
    assert r.status_code == 422


async def test_login(client: httpx.AsyncClient, settings: Settings) -> None:
    await _register(client)
    ok = await client.post(
        "/api/v1/auth/login", json={"email": "ada@example.com", "password": PASSWORD}
    )
    assert ok.status_code == 200
    assert decode_token(ok.json()["refresh_token"], "refresh", settings)

    for email, password in [(EMAIL, "yanlis-sifre"), ("nobody@example.com", PASSWORD)]:
        bad = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert bad.status_code == 401
        assert bad.json()["error"]["code"] == "INVALID_CREDENTIALS"  # same answer for both
        assert bad.headers["www-authenticate"] == "Bearer"


async def test_dev_user_without_password_cannot_log_in(client: httpx.AsyncClient) -> None:
    await client.get("/api/v1/reports")  # creates the password-less dev user
    r = await client.post(
        "/api/v1/auth/login", json={"email": "dev@mara.local", "password": "anything-goes"}
    )
    assert r.status_code == 401


async def test_refresh_rotates_and_checks_token_type(client: httpx.AsyncClient) -> None:
    tokens = await _register(client)
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    assert r.json()["access_token"] != tokens["access_token"]
    # An access token is not a refresh token, and vice versa.
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert r.status_code == 401
    r = await client.get("/api/v1/reports", headers=_bearer(tokens["refresh_token"]))
    assert r.status_code == 401


async def test_token_identifies_the_user_and_isolates_data(client: httpx.AsyncClient) -> None:
    ada = (await _register(client))["access_token"]
    bob = (await _register(client, "bob@example.com"))["access_token"]
    created = await client.post(
        "/api/v1/research", json={"question": "Ada'nın sorusu yeterince uzun"}, headers=_bearer(ada)
    )
    assert created.status_code == 202
    job_id = created.json()["job_id"]
    assert (await client.get(f"/api/v1/research/{job_id}", headers=_bearer(ada))).status_code == 200
    # Another user and the tokenless dev user cannot see it.
    assert (await client.get(f"/api/v1/research/{job_id}", headers=_bearer(bob))).status_code == 404
    assert (await client.get(f"/api/v1/research/{job_id}")).status_code == 404


@pytest.mark.parametrize(
    "token",
    ["not-a-jwt", jwt.encode({"sub": str(uuid.uuid4()), "typ": "access"}, "x" * 40, "HS256")],
)
async def test_invalid_token_is_401_even_when_auth_is_optional(
    client: httpx.AsyncClient, token: str
) -> None:
    r = await client.get("/api/v1/reports", headers=_bearer(token))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_TOKEN"


async def test_expired_and_foreign_tokens(client: httpx.AsyncClient, settings: Settings) -> None:
    await _register(client)
    expired = create_token(
        uuid.uuid4(), "access", settings, now=datetime.now(UTC) - timedelta(days=1)
    )
    r = await client.get("/api/v1/reports", headers=_bearer(expired))
    assert r.json()["error"]["code"] == "TOKEN_EXPIRED"
    # Valid signature, but the user does not exist (deleted account).
    ghost = create_token(uuid.uuid4(), "access", settings)
    assert (await client.get("/api/v1/reports", headers=_bearer(ghost))).status_code == 401
    # "alg: none" is never accepted.
    unsigned = jwt.encode(
        {"sub": str(uuid.uuid4()), "typ": "access", "exp": 9e9, "iat": 0}, "", "none"
    )
    assert (await client.get("/api/v1/reports", headers=_bearer(unsigned))).status_code == 401


@pytest.fixture
async def strict_client(database: Database) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        ENV="test",
        LOG_JSON=False,
        AUTH_REQUIRED=True,
        RATE_LIMIT_AUTH="3/minute",
        RATE_LIMIT_DEFAULT="20/minute",
        _env_file=None,
    )
    application = create_app(settings)
    application.state.db = database
    application.state.runner = fake_run_research
    transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_auth_required_rejects_tokenless_requests(strict_client: httpx.AsyncClient) -> None:
    r = await strict_client.get("/api/v1/reports")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"
    assert (await strict_client.get("/api/v1/health")).status_code == 200  # public
    token = (await _register(strict_client))["access_token"]
    assert (await strict_client.get("/api/v1/reports", headers=_bearer(token))).status_code == 200


async def test_sse_accepts_token_in_query(strict_client: httpx.AsyncClient) -> None:
    token = (await _register(strict_client))["access_token"]
    job = await strict_client.post(
        "/api/v1/research",
        json={"question": "SSE için yeterince uzun soru"},
        headers=_bearer(token),
    )
    job_id = job.json()["job_id"]
    for _ in range(100):  # let the fake job finish so the stream ends
        st = await strict_client.get(f"/api/v1/research/{job_id}", headers=_bearer(token))
        if st.json()["status"] == "completed":
            break
        await asyncio.sleep(0.02)
    url = f"/api/v1/research/{job_id}/events"
    assert (await strict_client.get(url)).status_code == 401
    r = await strict_client.get(url, params={"access_token": token})
    assert r.status_code == 200
    assert "event: completed" in r.text


async def test_auth_endpoints_are_rate_limited(strict_client: httpx.AsyncClient) -> None:
    body = {"email": "x@example.com", "password": "yanlis-sifre"}
    codes = [
        (await strict_client.post("/api/v1/auth/login", json=body)).status_code for _ in range(4)
    ]
    assert codes == [401, 401, 401, 429]
    r = await strict_client.post("/api/v1/auth/login", json=body)
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    assert r.headers["retry-after"] == "60"


async def test_default_limit_spares_health(strict_client: httpx.AsyncClient) -> None:
    for _ in range(25):
        assert (await strict_client.get("/api/v1/health")).status_code == 200
    codes = [(await strict_client.get("/api/v1/reports")).status_code for _ in range(21)]
    assert codes[-1] == 429


def test_password_helpers() -> None:
    h = hash_password(PASSWORD)
    assert verify_password(h, PASSWORD)
    assert not verify_password(h, "baska")
    assert not verify_password(None, PASSWORD)
    assert not verify_password("bozuk-hash", PASSWORD)


async def test_429_keeps_cors_and_request_id(strict_client: httpx.AsyncClient) -> None:
    headers = {"Origin": "http://localhost:3000"}
    r = None
    for _ in range(21):
        r = await strict_client.get("/api/v1/reports", headers=headers)
    assert r is not None and r.status_code == 429
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert r.json()["error"]["request_id"]
