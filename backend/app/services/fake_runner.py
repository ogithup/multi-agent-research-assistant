"""Deterministic stand-in for the pipeline (no LLM / search API calls).

Enabled with ``USE_FAKE_RUNNER=true``. Emits the same SSE event types as the graph
so the live page can be built and demoed without API keys: a plan, per-sub-question
searcher steps, token/cost figures and a report streamed section by section. The
report is clearly labelled as sample output and contains no numeric claims.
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

SUB_QUESTIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "q1",
        "Hafif yüz tanıma modelleri LFW doğrulamasında nasıl sonuç veriyor?",
        ("lightweight face recognition LFW accuracy", "EdgeFace LFW"),
    ),
    (
        "q2",
        "IJB-C protokolünde modeller nasıl karşılaştırılıyor?",
        ("IJB-C verification benchmark", "GhostFaceNets IJB-C"),
    ),
    (
        "q3",
        "Parametre sayısı ve FLOPs açısından hangi model daha verimli?",
        ("EdgeFace parameters FLOPs", "MobileFaceNets efficiency"),
    ),
)

# (agent, tokens, cost_usd): fixed figures so the cost meter has something to show.
_STEP_USAGE = {
    "planner": (1200, 0.004),
    "searcher": (800, 0.002),
    "reader": (3500, 0.012),
    "analyst": (4200, 0.018),
    "writer": (3000, 0.015),
}


def _sub_question_payload() -> list[dict[str, object]]:
    return [
        {"id": qid, "question": text, "queries": list(queries), "source_types": ["web"]}
        for qid, text, queries in SUB_QUESTIONS
    ]


async def _step(
    emit: EmitFn, agent: str, sub_question_id: str | None = None, **extra: object
) -> None:
    base: dict[str, object] = {"agent": agent}
    if sub_question_id is not None:
        base["sub_question_id"] = sub_question_id
    await emit(AgentEvent(type="agent_started", data=dict(base)))
    await asyncio.sleep(STEP_DELAY_SECONDS)
    tokens, cost = _STEP_USAGE[agent]
    await emit(
        AgentEvent(
            type="agent_finished",
            data={**base, **extra, "duration_ms": 10, "tokens": tokens, "cost_usd": cost},
        )
    )


def _report_sections(job: ResearchJobInput) -> list[str]:
    bibliography = "\n".join(f"[{s.n}] {s.title} - {s.url}" for s in FAKE_SOURCES)
    return [
        f"""# {job.question}

> **Örnek çıktı (fake runner).** Bu rapor gerçek ajanlar tarafından üretilmedi;
> API ve arayüz akışını test etmek için sabit içeriktir.

""",
        """## Özet
Bu bölümde araştırma sorusunun kısa cevabı yer alacak [1][2].

""",
        """## Bulgular
- Hafif yüz tanıma modelleri için birincil kaynaklar [1], [2] ve [3].
- Doğruluk karşılaştırmasında kullanılan veri kümeleri [4] ve [5].

""",
        """## Sınırlılıklar
Fake runner sayısal değer üretmez; gerçek değerler MVP graph ile gelir.

""",
        f"""## Kaynakça
{bibliography}
""",
    ]


async def run_research(job: ResearchJobInput, emit: EmitFn) -> RunnerResult:
    await _step(emit, "planner", sub_questions=_sub_question_payload())
    for qid, _, _ in SUB_QUESTIONS:
        await _step(emit, "searcher", qid)

    await emit(AgentEvent(type="agent_started", data={"agent": "reader"}))
    await asyncio.sleep(STEP_DELAY_SECONDS)
    for i, source in enumerate(FAKE_SOURCES, start=1):
        await emit(
            AgentEvent(
                type="source_found",
                data={"source_id": f"s{i}", "title": source.title, "url": source.url},
            )
        )
    tokens, cost = _STEP_USAGE["reader"]
    await emit(
        AgentEvent(
            type="agent_finished",
            data={"agent": "reader", "duration_ms": 10, "tokens": tokens, "cost_usd": cost},
        )
    )
    await _step(emit, "analyst")

    await emit(AgentEvent(type="agent_started", data={"agent": "writer"}))
    sections = _report_sections(job)
    for section in sections:
        await emit(AgentEvent(type="report_delta", data={"markdown": section}))
        await asyncio.sleep(STEP_DELAY_SECONDS)
    tokens, cost = _STEP_USAGE["writer"]
    await emit(
        AgentEvent(
            type="agent_finished",
            data={"agent": "writer", "duration_ms": 10, "tokens": tokens, "cost_usd": cost},
        )
    )
    return RunnerResult(
        markdown="".join(sections),
        summary="Fake runner tarafından üretilen örnek rapor.",
        sources=list(FAKE_SOURCES),
        cost_usd=round(sum(c for _, c in _STEP_USAGE.values()) + 2 * _STEP_USAGE["searcher"][1], 6),
        plan={
            "sub_questions": [
                {"id": qid, "text": text, "queries": list(queries), "source_types": ["web"]}
                for qid, text, queries in SUB_QUESTIONS
            ],
            "rationale": "Sabit örnek plan.",
            "runner": "fake",
        },
    )
