"""SSE progress stream (FR-15). Implemented in S2-MU-2.

Event types and payloads are defined in ``app.schemas.events`` and published in
OpenAPI under ``components.schemas`` (``*Event``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Header

from app.api.deps import ERROR_RESPONSES, NOT_IMPLEMENTED_RESPONSE
from app.core.errors import NotImplementedYetError

router = APIRouter(prefix="/research", tags=["research"])


@router.get(
    "/{id}/events",
    summary="Server-Sent Events stream of job progress",
    responses={
        200: {
            "description": (
                "text/event-stream. Event names: agent_started, source_found, agent_finished, "
                "critique, report_delta, completed, failed. Each message id is the job_events "
                "sequence; reconnect with Last-Event-ID to replay missed events."
            ),
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        **ERROR_RESPONSES,
        **NOT_IMPLEMENTED_RESPONSE,
    },
)
async def research_events(
    id: uuid.UUID,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> None:
    raise NotImplementedYetError("Ships in S2-MU-2")
