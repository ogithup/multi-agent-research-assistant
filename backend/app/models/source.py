from __future__ import annotations

from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.models.enums import SourceType


class Source(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A fetched document. Shared across users: the same paper is indexed once."""

    __tablename__ = "sources"

    url: Mapped[str] = mapped_column(Text, unique=True)
    doi: Mapped[str | None] = mapped_column(String(255), index=True)
    title: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(32), default=SourceType.WEB.value)
    fetched_at: Mapped[datetime | None]
    # sha256 of the cleaned content; used to skip re-indexing unchanged pages.
    hash: Mapped[str | None] = mapped_column(String(64))
