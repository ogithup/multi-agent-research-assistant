"""Agent registry: agents register themselves, the graph never imports them directly."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import TypeVar

from app.agents.base import BaseAgent

T = TypeVar("T")

_AGENTS: dict[str, type[BaseAgent]] = {}


def register_agent(name: str) -> Callable[[type[T]], type[T]]:
    def decorator(cls: type[T]) -> type[T]:
        if name in _AGENTS and _AGENTS[name] is not cls:
            raise ValueError(f"agent '{name}' already registered")
        cls.name = name  # type: ignore[attr-defined]
        _AGENTS[name] = cls  # type: ignore[assignment]
        return cls

    return decorator


def _discover(name: str) -> None:
    """Import app.agents.<name>.agent so that the agent can register itself."""
    if name in _AGENTS or not name.isidentifier():
        return
    package = f"app.agents.{name}"
    try:
        import_module(f"{package}.agent")
    except ModuleNotFoundError as exc:
        if exc.name not in {package, f"{package}.agent"}:
            raise


def get_agent(name: str) -> BaseAgent:
    _discover(name)
    try:
        return _AGENTS[name]()
    except KeyError:
        raise KeyError(f"agent '{name}' is not registered") from None


def has_agent(name: str) -> bool:
    _discover(name)
    return name in _AGENTS


def list_agents() -> list[str]:
    return sorted(_AGENTS)


def unregister_agent(name: str) -> None:
    """Test helper."""
    _AGENTS.pop(name, None)
