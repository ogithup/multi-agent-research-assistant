"""Writer: v0 (tek LLM çağrısı) ve v1 (bölüm bölüm, akışlı) aynı ajanda.

Analiz doluysa v1 çalışır; analiz yoksa (Sprint 1 MVP graph'ı) v0 aynen çalışır.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, ClassVar

from app.agents.base import AgentContext
from app.agents.writer.citations import (
    build_bibliography,
    is_valid_source_link,
    map_citations_to_sources,
    remove_citations,
)
from app.agents.writer.report_v1 import run_v1
from app.orchestrator.contracts import Analysis, Citation, Evidence, Report, Source
from app.orchestrator.registry import register_agent
from app.orchestrator.state import ResearchState

MAX_CONTENT_CHARS = 2000
PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"
# The bibliography is built from real sources, so any model-written one is dropped.
_MODEL_BIBLIOGRAPHY = re.compile(r"^##\s*Kaynakça\b.*?(?=^##\s|\Z)", re.MULTILINE | re.DOTALL)
_SUMMARY = re.compile(r"^##\s*Özet\s*\n(.*?)(?=^##\s|\Z)", re.MULTILINE | re.DOTALL)
_DOCUMENT_TAG = re.compile(r"<(/?\s*document)", re.IGNORECASE)


def _as_data(text: str) -> str:
    """Stop untrusted text from opening or closing a <document> block."""
    return _DOCUMENT_TAG.sub(r"&lt;\1", text)


def _document(n: int, source: Source, evidence: list[Evidence]) -> str:
    quotes = "\n".join(f"- {e.quote}" for e in evidence if e.source_id == source.id)
    body = f"{source.title}\n{quotes}\n{source.content[:MAX_CONTENT_CHARS]}"
    url = source.url.replace('"', "%22")
    return f'<document id="{source.id}" n="{n}" source="{url}">\n{_as_data(body)}\n</document>'


def _has_analysis(analysis: Analysis | None) -> bool:
    """v1 runs only when the Analyst produced findings or a table."""
    return analysis is not None and bool(
        analysis.findings or (analysis.table is not None and analysis.table.rows)
    )


@register_agent("writer")
class WriterAgent:
    """Writer: v1 (analizli, akışlı) veya v0 (analizsiz) rapor üretir."""

    name: ClassVar[str] = "writer"

    async def run(self, state: ResearchState, ctx: AgentContext) -> dict[str, Any]:
        if _has_analysis(state.get("analysis")):
            return await run_v1(state, ctx)

        usable = [
            s for s in state["sources"] if s.accessible and is_valid_source_link(s.url or s.doi)
        ]
        inaccessible = [s.url for s in state["sources"] if not s.accessible]
        if not usable:
            # No material means no LLM call: the model would have to invent the report.
            message = "Doğrulanmış kaynak bulunamadığı için rapor üretilemedi."
            markdown = f"# {state['question']}\n\n{message}\n"
            report = Report(
                markdown=markdown, inaccessible_sources=inaccessible, partial=True, summary=message
            )
            return {"report": report}

        analysis = state["analysis"]
        documents = "\n\n".join(
            _document(n, source, state["evidence"]) for n, source in enumerate(usable, 1)
        )
        prompt = (
            f"Soru: {state['question']}\n"
            f"Rapor dili: {state['params'].lang}\n"
            f"Analiz: {analysis.model_dump_json() if analysis else 'yok'}\n\n"
            f"{documents}\n\nAtıflarda belgenin n numarasını kullan."
        )
        body = str(
            await ctx.llm.complete(
                role="writer", system=PROMPT_PATH.read_text(encoding="utf-8"), prompt=prompt
            )
        )
        body = _MODEL_BIBLIOGRAPHY.sub("", body).strip()
        matched, invalid = map_citations_to_sources(body, usable)
        body = remove_citations(body, invalid)
        summary = _SUMMARY.search(body)
        report = Report(
            markdown=f"{body}\n\n{build_bibliography(matched)}\n",
            summary=summary.group(1).strip() if summary else "",
            citations=[Citation(n=e.index, source_id=e.source_id) for e in matched],
            inaccessible_sources=inaccessible,
            partial=not matched,
        )
        return {"report": report}
