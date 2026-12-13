"""GET /reports/{id}/trace — "How was this produced?" (FR-20, S3-MU-3).

Built from the job's own ``job_events``: every agent step already reports
``agent_finished {agent, duration_ms, tokens, cost_usd, ...}`` (S3-OG), so the trace
works without Langfuse. ``trace_id`` is the job id, which is also the Langfuse trace id.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models import JobEvent, Report, ResearchJob, User
from app.schemas.report import ReportTrace, TraceStep

PREVIEW_CHARS = 240
# agent_finished fields that are shown as columns, not in the output preview.
_STANDARD = {"agent", "sub_question_id", "duration_ms", "tokens", "cost_usd", "ts"}


def _preview(value: Any) -> str | None:
    if value in (None, "", {}, []):
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= PREVIEW_CHARS else text[: PREVIEW_CHARS - 1] + "…"


def _sub_questions(plan: dict[str, Any] | None) -> dict[str, str]:
    items = (plan or {}).get("sub_questions") or []
    return {str(i.get("id")): str(i.get("text") or i.get("question") or "") for i in items}


def _input_for(payload: dict[str, Any], question: str, subs: dict[str, str]) -> str | None:
    sq = payload.get("sub_question_id")
    if sq is not None:
        return _preview(f"{sq}: {subs.get(str(sq), '')}".strip(": "))
    if payload.get("agent") == "planner":
        return _preview(question)
    return None


def _output_for(payload: dict[str, Any]) -> str | None:
    if "sub_questions" in payload:
        n = len(payload["sub_questions"] or [])
        return _preview(
            f"{n} alt soru: "
            + "; ".join(str(q.get("question", "")) for q in payload["sub_questions"] or [])
        )
    extra = {k: v for k, v in payload.items() if k not in _STANDARD}
    return _preview(extra)


def _finished_at(event: JobEvent) -> datetime:
    ts = event.payload.get("ts")
    if isinstance(ts, int | float):
        return datetime.fromtimestamp(float(ts), tz=UTC)
    at = event.ts
    return at if at.tzinfo else at.replace(tzinfo=UTC)


async def get_trace(session: AsyncSession, user: User, report_id: uuid.UUID) -> ReportTrace:
    row = (
        await session.execute(
            select(Report.id, ResearchJob.id, ResearchJob.question, ResearchJob.plan)
            .join(ResearchJob, Report.job_id == ResearchJob.id)
            .where(
                Report.id == report_id,
                ResearchJob.user_id == user.id,
                ResearchJob.deleted_at.is_(None),
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Report not found", details={"report_id": str(report_id)})
    _, job_id, question, plan = row
    events = (
        await session.scalars(
            select(JobEvent)
            .where(JobEvent.job_id == job_id, JobEvent.type == "agent_finished")
            .order_by(JobEvent.id)
        )
    ).all()
    subs = _sub_questions(plan)
    steps: list[TraceStep] = []
    for event in events:
        p = dict(event.payload)
        duration_ms = max(0, int(p.get("duration_ms") or 0))
        steps.append(
            TraceStep(
                agent=str(p.get("agent") or "unknown"),
                started_at=_finished_at(event) - timedelta(milliseconds=duration_ms),
                duration_ms=duration_ms,
                tokens=max(0, int(p.get("tokens") or 0)),
                cost_usd=max(0.0, float(p.get("cost_usd") or 0.0)),
                input_preview=_input_for(p, question, subs),
                output_preview=_output_for(p),
            )
        )
    steps.sort(key=lambda s: s.started_at)
    return ReportTrace(report_id=report_id, trace_id=str(job_id), steps=steps)
