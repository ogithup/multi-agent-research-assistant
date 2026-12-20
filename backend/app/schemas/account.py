from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from app.schemas.common import APIModel


class MeRead(APIModel):
    """GET /me — the signed-in account."""

    id: uuid.UUID
    email: str
    created_at: datetime
    quota: int = Field(description="Research jobs allowed per rolling 24 h")
    memory_on: bool = Field(description="FR-19: past reports may inform new plans")
