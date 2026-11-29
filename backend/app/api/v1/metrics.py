"""Prometheus metrics (NFR-14). Implemented in S2-MU-4."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import NOT_IMPLEMENTED_RESPONSE
from app.core.errors import NotImplementedYetError

router = APIRouter(tags=["system"])


@router.get(
    "/metrics",
    summary="Prometheus metrics",
    responses={
        200: {"description": "Prometheus text format", "content": {"text/plain": {}}},
        **NOT_IMPLEMENTED_RESPONSE,
    },
)
async def metrics() -> None:
    raise NotImplementedYetError("Ships in S2-MU-4")
