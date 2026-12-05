"""Prometheus metrics (NFR-14), S2-MU-4."""

from __future__ import annotations

from fastapi import APIRouter, Response

from app.telemetry.metrics import render

router = APIRouter(tags=["system"])


@router.get(
    "/metrics",
    summary="Prometheus metrics",
    responses={200: {"description": "Prometheus text format", "content": {"text/plain": {}}}},
)
async def metrics() -> Response:
    body, content_type = render()
    return Response(content=body, media_type=content_type)
