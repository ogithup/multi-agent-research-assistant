from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.models.enums import JobStatus

if TYPE_CHECKING:
    from app.models.job_event import JobEvent
    from app.models.report import Report
    from app.models.user import User

_STATUS_VALUES = ", ".join(f"'{s.value}'" for s in JobStatus)


class ResearchJob(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "research_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN ({_STATUS_VALUES})", name="status_valid"),
        Index("ix_research_jobs_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    question: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    plan: Mapped[dict[str, Any] | None]
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED.value)
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), default=Decimal("0"), server_default="0"
    )
    # {"code": "...", "message": "..."} when status == failed
    error: Mapped[dict[str, Any] | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    # Soft delete for history (FR-17, Sprint 2).
    deleted_at: Mapped[datetime | None]

    user: Mapped[User] = relationship(back_populates="jobs")
    events: Mapped[list[JobEvent]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobEvent.id"
    )
    report: Mapped[Report | None] = relationship(back_populates="job", uselist=False)

    @property
    def job_status(self) -> JobStatus:
        return JobStatus(self.status)
