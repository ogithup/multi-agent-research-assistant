"""Deterministic stand-in for the pipeline (no LLM / search API calls).

Enabled with ``USE_FAKE_RUNNER=true``. Emits the same SSE event types as the graph
so the live page can be built against it. The report is clearly labelled as sample
output and contains no numeric claims.
"""

from __future__ import annotations

import asyncio

from app.agents.base import EmitFn
from app.orchestrator.contracts import AgentEvent, SourceType
from app.services.runner import ResearchJobInput, RunnerResult, RunnerSource

FAKE_SOURCES: tuple[RunnerSource, ...] = (
    RunnerSource(
        n=1,
        url="https://arxiv.org/abs/2307.01838",
        title="EdgeFace: Efficient Face Recognition Model for Edge Devices",
        type=SourceType.ARXIV,
    ),
    RunnerSource(
        n=2,
        url="https://doi.org/10.1109/ACCESS.2023.3266068",
        doi="10.1109/ACCESS.2023.3266068",
        title="GhostFaceNets: Lightweight Face Recognition Model From Cheap Operations",
    ),
    RunnerSource(
        n=3,
        url="https://arxiv.org/abs/1804.07573",
        title="MobileFaceNets: Efficient CNNs for Accurate Real-Time Face Verification",
        type=SourceType.ARXIV,
    ),
    RunnerSource(
        n=4,
        url="http://vis-www.cs.umass.edu/lfw/",
        title="Labeled Faces in the Wild (LFW)",
    ),
    RunnerSource(
        n=5,
        url="https://doi.org/10.1109/ICB2018.2018.00033",
        doi="10.1109/ICB2018.2018.00033",
        title="IARPA Janus Benchmark - C: Face Dataset and Protocol",
    ),
)

STEP_DELAY_SECONDS = 0.01


async def run_research(job: ResearchJobInput, emit: EmitFn) -> RunnerResult:
    for agent in ("searcher", "reader"):
        await emit(AgentEvent(type="agent_started", data={"agent": agent}))
        await asyncio.sleep(STEP_DELAY_SECONDS)
        if agent == "reader":
            for i, source in enumerate(FAKE_SOURCES, start=1):
                await emit(
                    AgentEvent(
                        type="source_found",
                        data={"source_id": f"s{i}", "title": source.title, "url": source.url},
                    )
                )
        await emit(AgentEvent(type="agent_finished", data={"agent": agent}))

    await emit(AgentEvent(type="agent_started", data={"agent": "writer"}))
    bibliography = "\n".join(f"[{s.n}] {s.title} - {s.url}" for s in FAKE_SOURCES)
    markdown = f"""# {job.question}

> **Örnek çıktı (fake runner).** Bu rapor gerçek ajanlar tarafından üretilmedi;
> API ve arayüz akışını test etmek için sabit içeriktir.

## Özet
Bu bölümde araştırma sorusunun kısa cevabı yer alacak [1][2].

## Bulgular
- Hafif yüz tanıma modelleri için birincil kaynaklar [1], [2] ve [3].
- Doğruluk karşılaştırmasında kullanılan veri kümeleri [4] ve [5].

## Sınırlılıklar
Fake runner sayısal değer üretmez; gerçek değerler MVP graph ile gelir.

## Kaynakça
{bibliography}
"""
    await emit(AgentEvent(type="agent_finished", data={"agent": "writer"}))
    return RunnerResult(
        markdown=markdown,
        summary="Fake runner tarafından üretilen örnek rapor.",
        sources=list(FAKE_SOURCES),
        plan={"sub_questions": [], "runner": "fake"},
    )
