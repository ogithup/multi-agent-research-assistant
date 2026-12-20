"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ErrorResponse, UnauthorizedError
from app.core.security import decode_token
from app.db.session import Database
from app.llm import LLMGateway
from app.models import User
from app.rag.embeddings import OllamaEmbeddingProvider
from app.rag.retriever import HybridRetriever
from app.services.followup_service import Answerer, ExtractiveAnswerer, LLMAnswerer
from app.services.runner import ResearchRunner, load_runner
from app.services.storage import MinioStorage, ObjectStorage
from app.services.users import get_or_create_user


def get_app_settings(request: Request) -> Settings:
    """Settings the app was created with (``create_app(settings)``).

    Use this instead of ``Depends(get_settings)`` so tests and tools that build an
    app with custom settings see them in every endpoint.
    """
    settings: Settings = request.app.state.settings
    return settings


AppSettings = Annotated[Settings, Depends(get_app_settings)]


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


async def get_db(db: Annotated[Database, Depends(get_database)]) -> AsyncIterator[AsyncSession]:
    """Request-scoped session; committed when the handler returns without error."""
    async with db.session() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


def _bearer_token(request: Request) -> str | None:
    """Access token from ``Authorization: Bearer`` or, for EventSource (which cannot
    send headers), the ``access_token`` query parameter."""
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    token = request.query_params.get("access_token")
    return token.strip() if token and token.strip() else None


async def get_current_user(request: Request, session: DbSession, settings: AppSettings) -> User:
    """FR-18 / S4-MU-1: the user of the access token.

    Without a token: 401 when AUTH_REQUIRED (staging/prod by default); otherwise the
    developer account, so local work, the UI and the tests keep running unchanged.
    """
    token = _bearer_token(request)
    if token is None:
        if settings.auth_required:
            raise UnauthorizedError()
        return await get_or_create_user(session, settings.DEV_USER_EMAIL)
    user_id = decode_token(token, "access", settings)
    user = await session.get(User, user_id)
    if user is None:  # deleted account (DELETE /me) or a token from another database
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_runner(request: Request) -> ResearchRunner:
    """Resolve the research runner once per app (tests may preset ``app.state.runner``)."""
    runner: ResearchRunner | None = getattr(request.app.state, "runner", None)
    if runner is None:
        runner = load_runner(request.app.state.settings)
        request.app.state.runner = runner
    return runner


def get_storage(request: Request) -> ObjectStorage:
    """Upload storage, created once per app (tests preset ``app.state.storage``)."""
    storage: ObjectStorage | None = getattr(request.app.state, "storage", None)
    if storage is None:
        storage = MinioStorage.from_settings(request.app.state.settings)
        request.app.state.storage = storage
    return storage


Storage = Annotated[ObjectStorage, Depends(get_storage)]


def get_export_storage(request: Request) -> ObjectStorage:
    """Export files (FR-13), ``exports`` bucket; tests preset ``app.state.export_storage``."""
    storage: ObjectStorage | None = getattr(request.app.state, "export_storage", None)
    if storage is None:
        settings: Settings = request.app.state.settings
        storage = MinioStorage.from_settings(settings, bucket=settings.S3_BUCKET_EXPORTS)
        request.app.state.export_storage = storage
    return storage


ExportStorage = Annotated[ObjectStorage, Depends(get_export_storage)]


def get_answerer(request: Request) -> Answerer:
    """Follow-up answerer (FR-14); tests preset ``app.state.answerer``."""
    answerer: Answerer | None = getattr(request.app.state, "answerer", None)
    if answerer is None:
        settings: Settings = request.app.state.settings
        if settings.USE_FAKE_RUNNER:
            answerer = ExtractiveAnswerer()
        else:

            def llm_factory() -> LLMGateway:
                from app import telemetry
                from app.llm.gateway import LiteLLMProvider

                return telemetry.instrument_gateway(
                    LLMGateway(LiteLLMProvider(), budget_usd=settings.ASK_BUDGET_USD)
                )

            answerer = LLMAnswerer(llm_factory)
        request.app.state.answerer = answerer
    return answerer


def get_retriever(request: Request, user: CurrentUser) -> HybridRetriever | None:
    """Per-user hybrid retriever; None when the app has no database (some tests)."""
    db: Database | None = getattr(request.app.state, "db", None)
    if db is None or db.engine.dialect.name != "postgresql":
        return None  # pgvector / full-text search need Postgres
    settings: Settings = request.app.state.settings
    return HybridRetriever(
        db, OllamaEmbeddingProvider(settings.OLLAMA_BASE_URL), user_id=str(user.id)
    )


# Reusable OpenAPI error documentation for route decorators.
ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    404: {"model": ErrorResponse, "description": "Not found"},
    422: {"model": ErrorResponse, "description": "Validation error"},
}
UNAUTHORIZED_RESPONSE: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "Missing, invalid or expired access token"},
}
NOT_IMPLEMENTED_RESPONSE: dict[int | str, dict[str, object]] = {
    501: {"model": ErrorResponse, "description": "Planned for a later sprint"},
}
