"""Critic'in LLM'den istediği çıktı şekli (sadece bu klasörde kullanılır)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ClaimCheck(BaseModel):
    claim_id: str
    verdict: Literal["supported", "partial", "unsupported"]
    reason: str = ""


class CriticOutput(BaseModel):
    checks: list[ClaimCheck] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    followup_queries: list[str] = Field(default_factory=list)
