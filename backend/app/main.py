"""FastAPI application factory.

Run locally with::

    uv run uvicorn app.main:app --reload
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import telemetry
from app.api.v1 import build_api_router
from app.core import ratelimit
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import REQUEST_ID_HEADER, RequestContextMiddleware, configure_logging
from app.core.openapi import install as install_openapi
from app.db.session import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        telemetry.init_telemetry(release=settings.APP_VERSION)  # no-op without Langfuse keys
        if getattr(app.state, "db", None) is None:
            app.state.db = Database(settings.DATABASE_URL, echo=settings.DATABASE_ECHO)
        created_arq_pool = False
        if getattr(app.state, "arq_pool", None) is None and settings.ENV != "test":
            from arq import create_pool
            from arq.connections import RedisSettings

            app.state.arq_pool = await create_pool(RedisSettings.from_dsn(settings.REDIS_URL))
            created_arq_pool = True
        created_redis = False
        if getattr(app.state, "redis", None) is None and settings.ENV != "test":
            from redis.asyncio import Redis

            app.state.redis = Redis.from_url(settings.REDIS_URL)
            created_redis = True
        try:
            yield
        finally:
            if created_redis and getattr(app.state, "redis", None) is not None:
                await app.state.redis.aclose()
            if created_arq_pool and getattr(app.state, "arq_pool", None) is not None:
                await app.state.arq_pool.aclose()
            await app.state.db.dispose()
            telemetry.get_tracer().flush()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        debug=settings.DEBUG,
        lifespan=lifespan,
        # Same URLs as the Makefile / README: http://localhost:8000/docs
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    # Tests may inject their own Database / arq_pool / redis before startup; see tests/conftest.py.
    app.state.db = None
    app.state.arq_pool = None
    app.state.redis = None

    # Innermost first: CORS and the request id also wrap 429 answers.
    ratelimit.install(app, settings)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    register_exception_handlers(app)
    app.include_router(build_api_router(), prefix=settings.API_V1_PREFIX)
    install_openapi(app)
    return app


app = create_app()
