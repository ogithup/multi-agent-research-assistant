from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.source import Source
    from app.models.user import User


class Upload(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A user's private PDF (FR-09, issue #104).

    Ownership is decided only here, on the server: ``user_id`` comes from the authenticated
    request, never from the client. The PDF's ``sources`` row (type ``upload``) is reachable
    through exactly one upload; searches must join through this table and filter on
    ``user_id`` and ``deleted_at IS NULL``. Until that join exists, uploads stay out of
    shared search (the retriever already restricts to web/arxiv/semantic_scholar).
    """

    __tablename__ = "uploads"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("ix_uploads_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # RESTRICT: the source and its chunks go away with the upload (service deletes both).
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="RESTRICT"), unique=True
    )
    filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(String(127))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    # Private MinIO/S3 object; never exposed to the client.
    object_key: Mapped[str] = mapped_column(Text, unique=True)
    deleted_at: Mapped[datetime | None]

    user: Mapped[User] = relationship()
    source: Mapped[Source] = relationship()
