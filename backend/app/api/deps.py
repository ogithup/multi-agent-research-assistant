"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ErrorResponse
from app.db.session import Database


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

# Reusable OpenAPI error documentation for route decorators.
ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    404: {"model": ErrorResponse, "description": "Not found"},
    422: {"model": ErrorResponse, "description": "Validation error"},
}
NOT_IMPLEMENTED_RESPONSE: dict[int | str, dict[str, object]] = {
    501: {"model": ErrorResponse, "description": "Planned for a later sprint"},
}
