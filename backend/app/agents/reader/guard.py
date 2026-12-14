"""Capabilities and model input formatting for the Reader."""

from dataclasses import dataclass
from html import escape
from typing import Any

from app.agents.base import ToolRegistryLike
from app.tools.base import ToolError

# Reader downloads or parses candidate sources. Search stays with Searcher.
_READ_TOOLS = frozenset({"fetch", "pdf"})


@dataclass(frozen=True)
class ReaderTools:
    _registry: ToolRegistryLike

    def get(self, name: str) -> Any:
        if name not in _READ_TOOLS:
            raise ToolError("Tool is unavailable to the Reader")
        return self._registry.get(name)


def render_document(content: str) -> str:
    """Serialize untrusted Reader model input without changing the original text."""
    return f"<document>\n{escape(content, quote=False)}\n</document>"
