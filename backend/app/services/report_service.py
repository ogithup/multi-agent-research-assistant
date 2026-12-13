from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import NotFoundError
from app.models import Report, ResearchJob, User
from app.orchestrator.contracts import SourceType
from app.schemas.common import Page
from app.schemas.report import ReportListItem, ReportRead, SourceRead


async def get_report(session: AsyncSession, user: User, report_id: uuid.UUID) -> ReportRead:
    row = (
        await session.execute(
            select(Report, ResearchJob.question)
            .join(ResearchJob, Report.job_id == ResearchJob.id)
            .options(selectinload(Report.sources))
            .where(
                Report.id == report_id,
                ResearchJob.user_id == user.id,
                ResearchJob.deleted_at.is_(None),
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Report not found", details={"report_id": str(report_id)})
    report, question = row
    return ReportRead(
        id=report.id,
        question=question,
        markdown=report.markdown,
        sources=[
            SourceRead(
                n=link.n,
                title=link.source.title or link.source.url,
                url=link.source.url,
                id=link.source.id,
                doi=link.source.doi,
                type=SourceType(link.source.type),
            )
            for link in report.sources
        ],
        job_id=report.job_id,
        title=report.title,
        summary=report.summary,
        inaccessible_sources=list(report.inaccessible_sources or []),
        partial=report.partial,
        created_at=report.created_at,
    )


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def list_reports(
    session: AsyncSession,
    user: User,
    *,
    query: str | None,
    page: int,
    page_size: int,
) -> Page[ReportListItem]:
    """The user's research history (FR-17), newest first, soft-deleted jobs hidden."""
    conditions = [ResearchJob.user_id == user.id, ResearchJob.deleted_at.is_(None)]
    if query and query.strip():
        pattern = f"%{_escape_like(query.strip())}%"
        conditions.append(
            ResearchJob.question.ilike(pattern, escape="\\")
            | Report.title.ilike(pattern, escape="\\")
        )
    total = await session.scalar(
        select(func.count())
        .select_from(Report)
        .join(ResearchJob, Report.job_id == ResearchJob.id)
        .where(*conditions)
    )
    rows = (
        await session.execute(
            select(Report, ResearchJob.question, ResearchJob.params)
            .join(ResearchJob, Report.job_id == ResearchJob.id)
            .where(*conditions)
            .order_by(Report.created_at.desc(), Report.id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
    ).all()
    return Page[ReportListItem](
        items=[
            ReportListItem(
                id=report.id,
                job_id=report.job_id,
                title=report.title,
                question=question,
                summary=report.summary,
                created_at=report.created_at,
                depth=params.get("depth"),
            )
            for report, question, params in rows
        ],
        total=total or 0,
        page=page,
        page_size=page_size,
    )


async def delete_report(session: AsyncSession, user: User, report_id: uuid.UUID) -> None:
    """Soft-delete: the job leaves the history, the rows stay (FR-17)."""
    job = (
        await session.execute(
            select(ResearchJob)
            .join(Report, Report.job_id == ResearchJob.id)
            .where(
                Report.id == report_id,
                ResearchJob.user_id == user.id,
                ResearchJob.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Report not found", details={"report_id": str(report_id)})
    job.deleted_at = datetime.now(UTC)
    await session.commit()
