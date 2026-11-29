from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.core.config import Settings

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    env: str


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
async def health(request: Request) -> HealthResponse:
    # The settings the app was created with (create_app(settings)), not a fresh env read.
    settings: Settings = request.app.state.settings
    return HealthResponse(status="ok", version=settings.APP_VERSION, env=settings.ENV)
