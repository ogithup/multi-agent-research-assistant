"""Account deletion — KVKK / GDPR right to erasure (NFR-13, S4-MU-3).

``DELETE /me`` removes everything the user created, at once (well inside the 24 h target):

* database: research jobs, job events, reports (+ report_sources, citations,
  embeddings), evidence, uploads and the user row — deleted child-first in one
  transaction. Uploaded PDFs own a private ``sources`` row (+ chunks), deleted too.
  Web sources are a shared, non-personal cache and stay.
* LangGraph checkpoints (``thread_id = job id``): they hold the question, plan and
  evidence of every job.
* object storage: uploaded files and exported reports.

Storage is cleaned after the database commit; a storage failure is logged with the
keys and does not undo the deletion (the objects are unreachable without the rows).
Not covered: Langfuse traces and Sentry events, which expire by their own retention
(see docs/security or the Fly README).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import structlog
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Chunk,
    Citation,
    Evidence,
    JobEvent,
    Report,
    ReportSource,
    ResearchJob,
    Source,
    Upload,
    User,
)
from app.services import export_service
from app.services.storage import ObjectStorage

logger = structlog.get_logger(__name__)

# Fixed statements (no string building): one per LangGraph checkpoint table.
_CHECKPOINT_DELETES: dict[str, str] = {
    "checkpoint_writes": "DELETE FROM checkpoint_writes WHERE thread_id = ANY(:threads)",
    "checkpoint_blobs": "DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:threads)",
    "checkpoints": "DELETE FROM checkpoints WHERE thread_id = ANY(:threads)",
}


@dataclass(slots=True)
class DeletionPlan:
    user_id: uuid.UUID
    job_ids: list[uuid.UUID] = field(default_factory=list)
    report_ids: list[uuid.UUID] = field(default_factory=list)
    upload_keys: list[str] = field(default_factory=list)


async def _delete_checkpoints(session: AsyncSession, job_ids: list[uuid.UUID]) -> None:
    if not job_ids or (await session.connection()).dialect.name != "postgresql":
        return
    threads = [str(j) for j in job_ids]
    for table, statement in _CHECKPOINT_DELETES.items():
        exists = await session.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": table})
        if exists:
            await session.execute(text(statement), {"threads": threads})


async def delete_account(session: AsyncSession, user: User) -> DeletionPlan:
    """Delete the user's rows. Call ``purge_objects`` after the session commits."""
    plan = DeletionPlan(user_id=user.id)
    plan.job_ids = list(
        await session.scalars(select(ResearchJob.id).where(ResearchJob.user_id == user.id))
    )
    if plan.job_ids:
        plan.report_ids = list(
            await session.scalars(select(Report.id).where(Report.job_id.in_(plan.job_ids)))
        )
    uploads = (
        await session.execute(
            select(Upload.id, Upload.source_id, Upload.object_key).where(Upload.user_id == user.id)
        )
    ).all()
    plan.upload_keys = [row.object_key for row in uploads]

    await _delete_checkpoints(session, plan.job_ids)
    # Children before parents, explicitly: the FKs cascade in Postgres, but the order
    # must also hold where cascades are off (SQLite tests) and for RESTRICT links.
    if plan.report_ids:
        await session.execute(delete(Citation).where(Citation.report_id.in_(plan.report_ids)))
        await session.execute(
            delete(ReportSource).where(ReportSource.report_id.in_(plan.report_ids))
        )
        await session.execute(delete(Report).where(Report.id.in_(plan.report_ids)))
    if plan.job_ids:
        await session.execute(delete(Evidence).where(Evidence.job_id.in_(plan.job_ids)))
        await session.execute(delete(JobEvent).where(JobEvent.job_id.in_(plan.job_ids)))
    await session.execute(delete(ResearchJob).where(ResearchJob.user_id == user.id))
    if uploads:
        source_ids = [u.source_id for u in uploads]
        await session.execute(delete(Upload).where(Upload.user_id == user.id))
        await session.execute(delete(Chunk).where(Chunk.source_id.in_(source_ids)))
        await session.execute(delete(Source).where(Source.id.in_(source_ids)))
    await session.execute(delete(User).where(User.id == user.id))
    await session.flush()
    logger.info(
        "account_deleted",
        user_id=str(user.id),
        jobs=len(plan.job_ids),
        reports=len(plan.report_ids),
        uploads=len(uploads),
    )
    return plan


async def purge_objects(
    plan: DeletionPlan, uploads: ObjectStorage | None, exports: ObjectStorage | None
) -> None:
    if uploads is not None:
        for key in plan.upload_keys:
            try:
                await uploads.delete(key)
            except Exception as exc:
                logger.error("account_upload_purge_failed", key=key, error=type(exc).__name__)
    if exports is not None:
        for report_id in plan.report_ids:
            await export_service.delete_exports(exports, plan.user_id, report_id)
