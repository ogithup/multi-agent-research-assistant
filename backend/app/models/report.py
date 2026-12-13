from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, JSONType, UUIDPrimaryKeyMixin, VectorType

if TYPE_CHECKING:
    from app.models.evidence import Citation
    from app.models.research_job import ResearchJob
    from app.models.source import Source


class Report(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "reports"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"), unique=True
    )
    title: Mapped[str] = mapped_column(Text)
    markdown: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    # FR-08: URLs the pipeline could not read (paywall, 403, ...) and whether the
    # report was cut short (budget / cancel). Issue #37.
    inaccessible_sources: Mapped[list[str]] = mapped_column(
        JSONType, default=list, server_default="[]"
    )
    partial: Mapped[bool] = mapped_column(default=False, server_default=false())
    # Long-term memory (FR-19, S3-MU-2): embedding of the summary; HNSW index in migration 0003.
    embedding: Mapped[list[float] | None] = mapped_column(VectorType)

    job: Mapped[ResearchJob] = relationship(back_populates="report")
    sources: Mapped[list[ReportSource]] = relationship(
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ReportSource.n",
    )
    citations: Mapped[list[Citation]] = relationship(
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="Citation.n",
    )


class ReportSource(Base):
    """Bibliography entry ``[n]`` of a report.

    Which quotes support each ``[n]`` lives in ``citations`` (S3-MU-1).
    """

    __tablename__ = "report_sources"
    __table_args__ = (UniqueConstraint("report_id", "n", name="uq_report_sources_report_id_n"),)

    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="RESTRICT"), primary_key=True
    )
    n: Mapped[int] = mapped_column(Integer)

    report: Mapped[Report] = relationship(back_populates="sources")
    source: Mapped[Source] = relationship(lazy="joined")
