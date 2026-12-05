"""Testler için bellekte trace ağacı tutan Tracer (S2-FU-2).

    tracer = RecordingTracer()
    telemetry.set_tracer(tracer)
    ...
    assert tracer.one("span", "planner").parent is tracer.trace(job_id)
    print(tracer.render(job_id))   # okunabilir ağaç, hata ayıklarken

Entegrasyon testleri (S2-FU-1) uçtan uca trace hiyerarşisini bununla doğrular.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.telemetry.tracing import SpanHandle

Kind = Literal["trace", "span", "generation"]


@dataclass(eq=False)
class Observation:
    kind: Kind
    name: str
    trace_id: str
    parent: Observation | None = None
    input: Any = None
    output: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)
    model: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    level: str = "DEFAULT"
    status_message: str | None = None
    ended: bool = False
    start_time: datetime | None = None
    end_time: datetime | None = None
    user_id: str | None = None
    children: list[Observation] = field(default_factory=list)

    @property
    def path(self) -> str:
        names: list[str] = []
        node: Observation | None = self
        while node is not None:
            names.append(node.name)
            node = node.parent
        return " > ".join(reversed(names))


class _Handle:
    def __init__(self, obs: Observation) -> None:
        self.obs = obs

    def update(self, **kwargs: Any) -> None:
        _apply(self.obs, kwargs)

    def end(self, **kwargs: Any) -> None:
        _apply(self.obs, kwargs)
        self.obs.ended = True


def _apply(obs: Observation, kwargs: dict[str, Any]) -> None:
    if "output" in kwargs:
        obs.output = kwargs["output"]
    if "input" in kwargs:
        obs.input = kwargs["input"]
    if kwargs.get("metadata"):
        obs.metadata = {**obs.metadata, **kwargs["metadata"]}
    if "level" in kwargs:
        obs.level = kwargs["level"]
    if "status_message" in kwargs:
        obs.status_message = kwargs["status_message"]


class RecordingTracer:
    """telemetry.tracing.Tracer protokolünü uygular; hiçbir şey dışarı gitmez."""

    def __init__(self) -> None:
        self.observations: list[Observation] = []
        self.flushes = 0
        self._lock = threading.Lock()
        self._traces: dict[str, Observation] = {}

    # ---- Tracer protokolü ----
    def start_trace(
        self, *, trace_id: str, name: str, user_id: str | None, input: Any, metadata: dict[str, Any]
    ) -> SpanHandle:
        obs = Observation(
            kind="trace",
            name=name,
            trace_id=trace_id,
            input=input,
            metadata=dict(metadata),
            user_id=user_id,
        )
        with self._lock:
            self._traces[trace_id] = obs
            self.observations.append(obs)
        return _Handle(obs)

    def start_span(
        self,
        *,
        trace_id: str,
        parent: SpanHandle | None,
        name: str,
        input: Any,
        metadata: dict[str, Any],
    ) -> SpanHandle:
        obs = Observation(
            kind="span", name=name, trace_id=trace_id, input=input, metadata=dict(metadata)
        )
        self._attach(obs, parent)
        return _Handle(obs)

    def generation(
        self,
        *,
        trace_id: str,
        parent: SpanHandle | None,
        name: str,
        model: str,
        input: Any,
        output: Any,
        usage: dict[str, Any],
        metadata: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        error: str | None,
    ) -> None:
        obs = Observation(
            kind="generation",
            name=name,
            trace_id=trace_id,
            input=input,
            output=output,
            metadata=dict(metadata),
            model=model,
            usage=dict(usage),
            level="ERROR" if error else "DEFAULT",
            status_message=error,
            ended=True,
            start_time=start_time,
            end_time=end_time,
        )
        self._attach(obs, parent)

    def flush(self) -> None:
        self.flushes += 1

    # ---- sorgu yardımcıları ----
    def _attach(self, obs: Observation, parent: SpanHandle | None) -> None:
        with self._lock:
            if isinstance(parent, _Handle):
                obs.parent = parent.obs
            else:
                obs.parent = self._traces.get(obs.trace_id)
            if obs.parent is not None:
                obs.parent.children.append(obs)
            self.observations.append(obs)

    def trace(self, trace_id: str) -> Observation:
        return self._traces[trace_id]

    def find(self, kind: Kind | None = None, name: str | None = None) -> list[Observation]:
        return [
            o
            for o in self.observations
            if (kind is None or o.kind == kind) and (name is None or o.name == name)
        ]

    def one(self, kind: Kind, name: str) -> Observation:
        found = self.find(kind, name)
        if len(found) != 1:
            raise AssertionError(f"{kind} '{name}': {len(found)} adet bulundu\n{self.render()}")
        return found[0]

    def render(self, trace_id: str | None = None) -> str:
        roots = [self._traces[trace_id]] if trace_id else list(self._traces.values())
        roots += [o for o in self.observations if o.parent is None and o.kind != "trace"]
        lines: list[str] = []

        def walk(o: Observation, depth: int) -> None:
            extra = f" [{o.model}]" if o.model else ""
            flag = " !ERROR" if o.level == "ERROR" else ""
            lines.append(f"{'  ' * depth}{o.kind}:{o.name}{extra}{flag}")
            for c in o.children:
                walk(c, depth + 1)

        for r in roots:
            walk(r, 0)
        return "\n".join(lines)
