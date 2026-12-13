"""Bridge between the API/worker and the orchestrator (S1-OG-3, S2-MU-1).

A *runner* is ``async (job, emit) -> RunnerResult``:

- ``graph_runner()`` builds an ``AgentContext`` (LLM gateway with the job's budget,
  tool registry, ``emit``) and calls ``app.orchestrator.graph.run_research``.
- ``app.services.fake_runner.run_research`` is a deterministic stand-in used when
  ``USE_FAKE_RUNNER=true`` (no API keys needed).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from app.agents.base import AgentContext, EmitFn, LLMClient, ToolRegistryLike
from app.core.config import Settings
from app.orchestrator.contracts import ResearchParams, SourceType
from app.orchestrator.state import ResearchState

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver

    from app.memory import LongTermMemory
    from app.orchestrator.events import CancelSignal


class ResearchJobInput(BaseModel):
    job_id: str
    user_id: str
    question: str
    params: ResearchParams = Field(default_factory=ResearchParams)
    # FR-03: the plan the user approved; used only when the graph is paused at approval.
    approved_plan: dict[str, Any] | None = None


class RunnerSource(BaseModel):
    n: int = Field(ge=1)
    url: str
    title: str
    doi: str | None = None
    type: SourceType = SourceType.WEB


class RunnerResult(BaseModel):
    markdown: str
    summary: str | None = None
    # Bibliography: each entry is cited as [n] in the markdown.
    sources: list[RunnerSource] = Field(default_factory=list)
    inaccessible_sources: list[str] = Field(default_factory=list)
    partial: bool = False
    cost_usd: float = 0.0
    plan: dict[str, Any] | None = None


ResearchRunner = Callable[[ResearchJobInput, EmitFn], Awaitable[RunnerResult]]
LLMFactory = Callable[[ResearchJobInput], LLMClient]


def result_from_state(state: ResearchState) -> RunnerResult:
    """Convert the graph's final ``ResearchState`` into what the API stores."""
    report = state["report"]
    if report is None:
        raise RuntimeError("graph finished without a report")

    sources_by_id = {source.id: source for source in state["sources"]}
    bibliography: list[RunnerSource] = []
    seen_n: set[int] = set()
    for citation in sorted(report.citations, key=lambda c: c.n):
        source = sources_by_id.get(citation.source_id)
        if source is None or citation.n in seen_n:
            continue
        seen_n.add(citation.n)
        bibliography.append(
            RunnerSource(
                n=citation.n,
                url=source.url,
                title=source.title or source.url,
                doi=source.doi,
                type=source.source_type,
            )
        )

    plan = state.get("plan")
    return RunnerResult(
        markdown=report.markdown,
        summary=report.summary or None,
        sources=bibliography,
        inaccessible_sources=list(report.inaccessible_sources),
        partial=report.partial,
        cost_usd=state["cost"].total_usd,
        plan=plan.model_dump(mode="json") if plan is not None else None,
    )


def _default_llm(job: ResearchJobInput) -> LLMClient:
    from app import telemetry
    from app.llm.gateway import LiteLLMProvider, LLMGateway

    # One gateway per job: it owns the job's CostLedger and budget (NFR-09).
    # instrument_gateway records every provider call as a Langfuse generation.
    return telemetry.instrument_gateway(
        LLMGateway(LiteLLMProvider(), budget_usd=job.params.max_budget_usd)
    )


def _default_tools() -> ToolRegistryLike:
    from app.tools import default_registry

    return default_registry


def graph_runner(
    *,
    llm_factory: LLMFactory | None = None,
    tools: ToolRegistryLike | None = None,
    cancel: CancelSignal | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    memory: LongTermMemory | None = None,
) -> ResearchRunner:
    """Runner backed by the real LangGraph pipeline. Tests inject FakeLLM / fake tools.

    With ``memory`` (FEATURE_MEMORY), the user's most similar previous reports are handed
    to the Planner through ``ctx.settings`` (FR-19)."""

    async def run(job: ResearchJobInput, emit: EmitFn) -> RunnerResult:
        from app.orchestrator.contracts import ResearchPlan
        from app.orchestrator.graph import ResearchJob, run_research

        settings: dict[str, Any] = {}
        if memory is not None:
            settings = await memory.settings_for(
                user_id=job.user_id, question=job.question, job_id=job.job_id
            )
        ctx = AgentContext(
            llm=(llm_factory or _default_llm)(job),
            tools=tools if tools is not None else _default_tools(),
            emit=emit,
            settings=settings,
        )
        final = await run_research(
            ResearchJob(
                job_id=job.job_id, user_id=job.user_id, question=job.question, params=job.params
            ),
            ctx,
            cancel=cancel,
            checkpointer=checkpointer,
            approved_plan=(
                ResearchPlan.model_validate(job.approved_plan) if job.approved_plan else None
            ),
        )
        return result_from_state(final)

    return run


def load_runner(
    settings: Settings,
    *,
    cancel: CancelSignal | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    memory: LongTermMemory | None = None,
) -> ResearchRunner:
    if settings.USE_FAKE_RUNNER:
        from app.services.fake_runner import run_research as fake_run_research

        return fake_run_research
    return graph_runner(cancel=cancel, checkpointer=checkpointer, memory=memory)
