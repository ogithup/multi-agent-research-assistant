"""Report endpoints (FR-12..14, FR-17, FR-20).

History, report, delete (S1-MU-3, S2-MU-3), ask and trace (S3-MU-3), export (S4-MU-2).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import (
    ERROR_RESPONSES,
    NOT_IMPLEMENTED_RESPONSE,
    CurrentUser,
    DbSession,
    ExportStorage,
    get_answerer,
    get_retriever,
)
from app.rag.retriever import HybridRetriever
from app.schemas.common import Page
from app.schemas.report import (
    AskRequest,
    AskResponse,
    ExportFormat,
    ReportListItem,
    ReportRead,
    ReportTrace,
)
from app.services import export_service, followup_service, report_service, trace_service
from app.services.followup_service import Answerer

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get(
    "",
    response_model=Page[ReportListItem],
    summary="Research history — FR-17",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def list_reports(
    session: DbSession,
    user: CurrentUser,
    query: Annotated[str | None, Query(max_length=200)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[ReportListItem]:
    return await report_service.list_reports(
        session, user, query=query, page=page, page_size=page_size
    )


@router.get(
    "/{id}",
    response_model=ReportRead,
    summary="Report with its sources",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def get_report(id: uuid.UUID, session: DbSession, user: CurrentUser) -> ReportRead:
    return await report_service.get_report(session, user, id)


@router.delete(
    "/{id}",
    status_code=204,
    summary="Soft-delete a report from history — FR-17",
    responses={**ERROR_RESPONSES, **NOT_IMPLEMENTED_RESPONSE},
)
async def delete_report(id: uuid.UUID, session: DbSession, user: CurrentUser) -> None:
    await report_service.delete_report(session, user, id)


@router.post(
    "/{id}/ask",
    response_model=AskResponse,
    summary="Follow-up question over the report's sources — FR-14",
    responses={**ERROR_RESPONSES},
)
async def ask_report(
    id: uuid.UUID,
    body: AskRequest,
    session: DbSession,
    user: CurrentUser,
    answerer: Annotated[Answerer, Depends(get_answerer)],
    retriever: Annotated[HybridRetriever | None, Depends(get_retriever)],
) -> AskResponse:
    return await followup_service.ask(
        session, user, id, body.question, answerer=answerer, retriever=retriever
    )


@router.get(
    "/{id}/export",
    summary="Export as PDF or Markdown — FR-13",
    responses={
        200: {
            "description": "The exported file",
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}},
                "text/markdown": {"schema": {"type": "string"}},
            },
        },
        **ERROR_RESPONSES,
    },
)
async def export_report(
    id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
    storage: ExportStorage,
    format: ExportFormat = "md",
) -> Response:
    report = await report_service.get_report(session, user, id)
    file = await export_service.export_report(report, user.id, format, storage)
    return Response(
        content=file.content,
        media_type=file.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{file.filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get(
    "/{id}/trace",
    response_model=ReportTrace,
    summary="Agent steps, tokens and timings — FR-20",
    responses={**ERROR_RESPONSES},
)
async def get_report_trace(id: uuid.UUID, session: DbSession, user: CurrentUser) -> ReportTrace:
    return await trace_service.get_trace(session, user, id)
