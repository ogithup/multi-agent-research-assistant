"""Analyst'in LLM'den istediği çıktı şekli (sadece bu klasörde kullanılır)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Finding(BaseModel):
    statement: str
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "medium"


class TableCell(BaseModel):
    subject: str  # ör. "EdgeFace"
    value: str  # ör. "99.73%"
    evidence_ids: list[str] = Field(default_factory=list)


class TableRow(BaseModel):
    metric: str  # ör. "LFW doğruluk"
    cells: list[TableCell] = Field(default_factory=list)


class ConflictClaim(BaseModel):
    evidence_id: str
    value: str


class Contradiction(BaseModel):
    topic: str
    claims: list[ConflictClaim] = Field(default_factory=list)
    note: str = ""


class AnalystOutput(BaseModel):
    findings: list[Finding] = Field(default_factory=list)
    table_rows: list[TableRow] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
