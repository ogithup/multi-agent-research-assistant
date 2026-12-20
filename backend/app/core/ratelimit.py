"""Rate limiting with slowapi (S4-MU-1, NFR-10).

* Every API request: ``RATE_LIMIT_DEFAULT`` per client IP (``DefaultLimitMiddleware``).
  /health and /metrics are exempt so uptime checks and Prometheus never get 429.
  (slowapi's own ASGI middleware keeps per-request state on the shared instance,
  which is unsafe with concurrent streaming responses, so this one is stateless.)
* register / login / refresh: an extra, stricter ``RATE_LIMIT_AUTH`` per client IP
  against password guessing (``auth_rate_limit`` dependency).

Counters live in Redis (shared by API replicas); tests use memory://. If Redis is
down the limiter fails open and logs, so a cache outage never takes the API down.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from limits import parse
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request as StarletteRequest
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import AppError, _envelope


class RateLimitedError(AppError):
    status_code = 429
    code = "RATE_LIMITED"


def build_limiter(settings: Settings) -> Limiter:
    return Limiter(
        key_func=get_remote_address,
        storage_uri=settings.rate_limit_storage,
        enabled=settings.RATE_LIMIT_ENABLED,
        swallow_errors=True,
        headers_enabled=False,
    )


class DefaultLimitMiddleware:
    """Pure ASGI: one ``hit`` per HTTP request under the API prefix, per client IP."""

    def __init__(self, app: ASGIApp, *, prefix: str, exempt_paths: frozenset[str]) -> None:
        self.app = app
        self.prefix = prefix
        self.exempt_paths = exempt_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path: str = scope.get("path", "")
        if (
            scope["type"] != "http"
            or scope.get("method") == "OPTIONS"  # CORS preflight
            or not path.startswith(self.prefix)
            or path in self.exempt_paths
        ):
            return await self.app(scope, receive, send)
        app_state = scope["app"].state
        limiter: Limiter = app_state.limiter
        settings: Settings = app_state.settings
        if limiter.enabled:
            item = parse(settings.RATE_LIMIT_DEFAULT)
            try:
                allowed = limiter.limiter.hit(
                    item, "default", get_remote_address(StarletteRequest(scope))
                )
            except Exception:  # storage down: fail open
                allowed = True
            if not allowed:
                response = _too_many(settings.RATE_LIMIT_DEFAULT)
                return await response(scope, receive, send)
        return await self.app(scope, receive, send)


def _too_many(limit: str) -> JSONResponse:
    return _envelope(
        429, "RATE_LIMITED", f"Too many requests ({limit})", headers={"Retry-After": "60"}
    )


def install(app: FastAPI, settings: Settings) -> Limiter:
    limiter = build_limiter(settings)
    app.state.limiter = limiter
    prefix = settings.API_V1_PREFIX
    app.add_middleware(
        DefaultLimitMiddleware,
        prefix=prefix,
        exempt_paths=frozenset({f"{prefix}/health", f"{prefix}/metrics"}),
    )
    return limiter


def auth_rate_limit(request: Request) -> None:
    """Stricter per-IP limit for the credential endpoints."""
    limiter: Limiter | None = getattr(request.app.state, "limiter", None)
    settings: Settings = request.app.state.settings
    if limiter is None or not limiter.enabled:
        return
    item = parse(settings.RATE_LIMIT_AUTH)
    try:
        allowed = limiter.limiter.hit(item, "auth", get_remote_address(request))
    except Exception:  # storage down: fail open, the default limit still applies
        return
    if not allowed:
        raise RateLimitedError(
            f"Too many attempts ({settings.RATE_LIMIT_AUTH})", headers={"Retry-After": "60"}
        )
