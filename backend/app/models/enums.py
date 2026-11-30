from __future__ import annotations

from enum import StrEnum

# Single source of truth for source types: the orchestrator contract (Oğuz).
from app.orchestrator.contracts import SourceType

__all__ = ["JobStatus", "SourceType"]


class JobStatus(StrEnum):
    """Lifecycle of a research job (Doküman 1, §5.1)."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
