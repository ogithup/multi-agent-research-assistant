from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class APIModel(BaseModel):
    """Base for every request/response schema (reads ORM objects, forbids unknown input)."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class Page(APIModel, Generic[T]):  # noqa: UP046 (explicit TypeVar keeps pydantic/mypy happy)
    items: list[T]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
