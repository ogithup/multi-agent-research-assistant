"""Deterministic FakeLLM for tests/dev: answers come from fixtures, never from the network."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.orchestrator.contracts import CostEntry, CostLedger

Response = str | dict[str, Any] | BaseModel | Callable[[str], Any]


class FakeLLM:
    """Implements the LLMClient protocol.

    `responses` maps a role to a response (or a list consumed in order, last one repeats).
    A response may be a str, a dict/BaseModel (structured), or a callable(prompt) -> any of those.
    `from_dir(path)` loads `<role>.json` fixture files (JSON value or {"text": "..."}).
    """

    def __init__(self, responses: dict[str, Response | list[Response]] | None = None) -> None:
        self.responses = responses or {}
        self.calls: list[dict[str, Any]] = []
        self.ledger = CostLedger()
        self._cursor: dict[str, int] = {}

    @classmethod
    def from_dir(cls, path: Path) -> FakeLLM:
        responses: dict[str, Response | list[Response]] = {}
        for file in Path(path).glob("*.json"):
            responses[file.stem] = json.loads(file.read_text(encoding="utf-8"))
        return cls(responses)

    async def complete(
        self,
        *,
        role: str,
        system: str,
        prompt: str,
        schema: type[BaseModel] | None = None,
        cache_system: bool = False,
    ) -> Any:
        self.calls.append({"role": role, "system": system, "prompt": prompt, "schema": schema})
        if role not in self.responses:
            raise KeyError(f"FakeLLM has no fixture for role '{role}'")
        raw = self.responses[role]
        if isinstance(raw, list):
            idx = self._cursor.get(role, 0)
            self._cursor[role] = idx + 1
            raw = raw[min(idx, len(raw) - 1)]
        value = raw(prompt) if callable(raw) else raw
        self.ledger = self.ledger.add(CostEntry(role=role, model="fake"))
        if schema is None:
            if isinstance(value, BaseModel):
                return value.model_dump_json()
            return value if isinstance(value, str) else json.dumps(value)
        if isinstance(value, schema):
            return value
        if isinstance(value, BaseModel):
            value = value.model_dump()
        if isinstance(value, str):
            value = json.loads(value)
        return schema.model_validate(value)
