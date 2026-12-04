from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import NotFoundError
from app.models import Report, ResearchJob, User
from app.orchestrator.contracts import SourceType
from app.schemas.report import ReportRead, SourceRead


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
