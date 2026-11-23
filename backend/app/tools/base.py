"""Async tool interface and registry used by the research workflow."""

from collections.abc import Callable
from importlib import import_module
from typing import Any, Protocol


class Tool(Protocol):
    async def run(self, *args: Any, **kwargs: Any) -> object: ...


class ToolError(RuntimeError):
    """A tool could not complete its operation."""


class ToolRegistry:
    """Resolve tools from factories so each caller can use its own instance."""

    def __init__(self, *, package: str | None = None) -> None:
        self._factories: dict[str, Callable[[], Tool]] = {}
        self._package = package

    def register[FactoryT: Callable[[], Tool]](self, name: str) -> Callable[[FactoryT], FactoryT]:
        def decorator(factory: FactoryT) -> FactoryT:
            if name in self._factories and self._factories[name] is not factory:
                raise ValueError(f"tool '{name}' already registered")
            self._factories[name] = factory
            return factory

        return decorator

    def get(self, name: str) -> Tool:
        if name not in self._factories and self._package and name.isidentifier():
            # Built-ins register when their matching module is imported.
            module = f"{self._package}.{name}"
            try:
                import_module(module)
            except ModuleNotFoundError as exc:
                if exc.name != module:
                    raise
        if name not in self._factories:
            raise KeyError(f"tool '{name}' is not registered")
        return self._factories[name]()


default_registry = ToolRegistry(package=__package__)
register_tool = default_registry.register
