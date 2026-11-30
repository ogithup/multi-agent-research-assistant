from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import String, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.research_job import ResearchJob

DEFAULT_DAILY_QUOTA = 20


class User(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    # Nullable until auth ships in Sprint 4 (the Sprint 1 dev user has no password).
    password_hash: Mapped[str | None] = mapped_column(String(255))
    quota: Mapped[int] = mapped_column(default=DEFAULT_DAILY_QUOTA, server_default="20")
    memory_on: Mapped[bool] = mapped_column(default=True, server_default=true())

    jobs: Mapped[list[ResearchJob]] = relationship(back_populates="user")
