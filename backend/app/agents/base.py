"""Agent interface. Agents are plain Python classes; no framework imports here."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol

from app.orchestrator.contracts import AgentEvent
from app.orchestrator.state import ResearchState

EmitFn = Callable[[AgentEvent], Awaitable[None]]


class LLMClient(Protocol):
    """Implemented by app.llm.gateway.LLMGateway and FakeLLM."""

    async def complete(
        self,
        *,
        role: str,
        system: str,
        prompt: str,
        schema: type[Any] | None = None,
        cache_system: bool = False,
    ) -> Any: ...


class ToolRegistryLike(Protocol):
    def get(self, name: str) -> Any: ...


class RetrieverLike(Protocol):
    async def search(self, query: str, *, job_id: str, k: int = 8) -> list[Any]: ...


async def _noop_emit(event: AgentEvent) -> None:
    return None


@dataclass
class AgentContext:
    """Dependencies handed to every agent: llm, tools, retriever, emit, settings."""

    llm: LLMClient
    tools: ToolRegistryLike | None = None
    retriever: RetrieverLike | None = None
    emit: EmitFn = _noop_emit
    settings: dict[str, Any] = field(default_factory=dict)


class BaseAgent(Protocol):
    name: ClassVar[str]

    async def run(self, state: ResearchState, ctx: AgentContext) -> dict[str, Any]:
        """Return a partial state update containing only this agent's own fields."""
        ...
