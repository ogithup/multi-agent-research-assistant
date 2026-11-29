from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from app.api.v1 import discover_routers
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.main import create_app


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000,http://example.test")
    return Settings(ENV="test", LOG_JSON=False)


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    application = create_app(settings)
    probe = APIRouter()

    @probe.get("/_probe/not-found")
    async def _not_found() -> None:
        raise NotFoundError("Research job not found", details={"id": "x"})

    @probe.get("/_probe/app-error")
    async def _app_error() -> None:
        raise AppError("Budget exceeded", code="BUDGET_EXCEEDED", status_code=402)

    @probe.get("/_probe/boom")
    async def _boom() -> None:
        raise RuntimeError("boom")

    @probe.get("/_probe/int")
    async def _needs_int(n: int) -> dict[str, int]:
        return {"n": n}

    application.include_router(probe)
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_health_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["env"] == "test"


async def test_request_id_is_generated_and_echoed(client: httpx.AsyncClient) -> None:
    generated = await client.get("/api/v1/health")
    assert generated.headers["X-Request-ID"]

    echoed = await client.get("/api/v1/health", headers={"X-Request-ID": "abc123"})
    assert echoed.headers["X-Request-ID"] == "abc123"


async def test_app_error_uses_envelope(client: httpx.AsyncClient) -> None:
    response = await client.get("/_probe/not-found")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["message"] == "Research job not found"
    assert error["details"] == {"id": "x"}
    assert error["request_id"] == response.headers["X-Request-ID"]


async def test_custom_app_error_code(client: httpx.AsyncClient) -> None:
    response = await client.get("/_probe/app-error")
    assert response.status_code == 402
    assert response.json()["error"]["code"] == "BUDGET_EXCEEDED"


async def test_unknown_route_returns_envelope(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_validation_error_envelope(client: httpx.AsyncClient) -> None:
    response = await client.get("/_probe/int", params={"n": "abc"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"][0]["loc"] == ["query", "n"]


async def test_unhandled_error_is_hidden(client: httpx.AsyncClient) -> None:
    response = await client.get("/_probe/boom")
    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert "boom" not in error["message"]


async def test_cors_allows_configured_origin(client: httpx.AsyncClient) -> None:
    response = await client.options(
        "/api/v1/health",
        headers={"Origin": "http://example.test", "Access-Control-Request-Method": "GET"},
    )
    assert response.headers["access-control-allow-origin"] == "http://example.test"


def test_cors_origins_parsed_from_comma_separated_string(settings: Settings) -> None:
    assert settings.CORS_ORIGINS == ["http://localhost:3000", "http://example.test"]


def test_router_discovery_finds_health() -> None:
    paths = {route.path for router in discover_routers() for route in router.routes}  # type: ignore[attr-defined]
    assert "/health" in paths


def test_openapi_and_docs_urls(app: FastAPI) -> None:
    assert app.openapi_url == "/openapi.json"
    assert app.docs_url == "/docs"
    assert "/api/v1/health" in app.openapi()["paths"]
