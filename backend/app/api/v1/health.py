from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import AppSettings, get_database
from app.db.session import Database

router = APIRouter(tags=["system"])


class HealthChecks(BaseModel):
    database: Literal["ok", "error"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    env: str
    checks: HealthChecks


@router.get("/health", response_model=HealthResponse, summary="Liveness and dependency check")
async def health(
    settings: AppSettings,
    db: Annotated[Database, Depends(get_database)],
) -> HealthResponse:
    database_ok = await db.ping()
    return HealthResponse(
        status="ok" if database_ok else "degraded",
        version=settings.APP_VERSION,
        env=settings.ENV,
        checks=HealthChecks(database="ok" if database_ok else "error"),
    )
