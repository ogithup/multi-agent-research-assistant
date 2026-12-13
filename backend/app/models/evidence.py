from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.chunk import Chunk
    from app.models.report import Report
    from app.models.research_job import ResearchJob
    from app.models.source import Source


class Evidence(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A quote the Reader extracted for one job (``app.orchestrator.contracts.Evidence``).

    Private to the job's user (unlike sources/chunks). ``key`` is the contract's evidence id
    (e.g. ``"e3"``) so analysis/critic/report references resolve without a lookup table.
    """

    __tablename__ = "evidence"
    __table_args__ = (
        UniqueConstraint("job_id", "key", name="uq_evidence_job_id_key"),
        CheckConstraint("score >= 0 AND score <= 1", name="score_range"),
        Index("ix_evidence_source_id", "source_id"),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("research_jobs.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id", ondelete="RESTRICT"))
    # The chunk the quote came from, when retrieval found it; re-indexing may remove it.
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"))
    sub_question_id: Mapped[str] = mapped_column(String(64))
    quote: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text, default="", server_default="")
    claim: Mapped[str] = mapped_column(Text, default="", server_default="")
    score: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")

    job: Mapped[ResearchJob] = relationship()
    source: Mapped[Source] = relationship()
    chunk: Mapped[Chunk | None] = relationship()


class Citation(Base):
    """Report citation ``[n]`` → the evidence behind it (FR-12, popover quote in S3-EZ-1).

    ``report_sources`` still maps ``n`` to the bibliography entry; this table adds which
    quotes support it. One ``n`` may be backed by several evidence rows.
    """

    __tablename__ = "citations"
    __table_args__ = (
        PrimaryKeyConstraint("report_id", "n", "evidence_id", name="pk_citations"),
        CheckConstraint("n >= 1", name="n_positive"),
        ForeignKeyConstraint(
            ["report_id"],
            ["reports.id"],
            ondelete="CASCADE",
            name="fk_citations_report_id_reports",
        ),
        ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence.id"],
            ondelete="CASCADE",
            name="fk_citations_evidence_id_evidence",
        ),
        Index("ix_citations_evidence_id", "evidence_id"),
    )

    report_id: Mapped[uuid.UUID] = mapped_column()
    n: Mapped[int] = mapped_column(Integer)
    evidence_id: Mapped[uuid.UUID] = mapped_column()

    report: Mapped[Report] = relationship(back_populates="citations")
    evidence: Mapped[Evidence] = relationship()
