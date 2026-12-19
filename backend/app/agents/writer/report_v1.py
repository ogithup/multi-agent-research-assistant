"""Writer v1 (S2-MA-2): writes the report from the Analysis and streams it section by section.

Numbers, the table and the bibliography are built by code, never by the LLM, so a
number can only appear if the Analyst grounded it in evidence. The LLM writes only
the summary and the limitations. Every finished section is sent as a ``report_delta``.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.agents.base import AgentContext
from app.agents.writer.citations import check_evidence_quotes, is_valid_source_link
from app.agents.writer.safety import (
    as_bullets,
    clean_finding,
    clean_model_text,
    limits_fallback,
    normalize_lang,
)
from app.llm.gateway import BudgetExceededError
from app.orchestrator.contracts import Analysis, Citation, ComparisonTable, Report, Source
from app.orchestrator.events import emit
from app.orchestrator.state import ResearchState

log = logging.getLogger(__name__)
PROMPT_DIR = Path(__file__).parent / "prompts"

Titles = dict[str, str]
TITLES: dict[str, Titles] = {
    "tr": {
        "summary": "Özet",
        "method": "Yöntem",
        "findings": "Bulgular",
        "table": "Karşılaştırma Tablosu",
        "unknowns": "Bilinmeyenler ve Çelişkiler",
        "unreachable": "Erişilemeyen Kaynaklar",
        "limits": "Sınırlılıklar",
        "refs": "Kaynakça",
        "none": "Yok.",
        "sources": "Kaynaklar",
        "unknown_h": "Bilinmeyenler",
        "conflict_h": "Çelişkiler",
    },
    "en": {
        "summary": "Summary",
        "method": "Method",
        "findings": "Findings",
        "table": "Comparison Table",
        "unknowns": "Unknowns and Contradictions",
        "unreachable": "Unreachable Sources",
        "limits": "Limitations",
        "refs": "References",
        "none": "None.",
        "sources": "Sources",
        "unknown_h": "Unknowns",
        "conflict_h": "Contradictions",
    },
}


# ---------- citation numbering ----------
@dataclass
class CitationMap:
    """Numbers sources in the order they are first cited."""

    source_numbers: dict[str, int] = field(default_factory=dict)  # source_id -> n
    evidence_to_source: dict[str, str] = field(default_factory=dict)
    sources: dict[str, Source] = field(default_factory=dict)  # citable sources only
    # Evidence whose quote is not in its source text: it must never back a [n] marker.
    unsupported: set[str] = field(default_factory=set)

    def numbers_for(self, evidence_ids: list[str]) -> list[int]:
        numbers: set[int] = set()
        for evidence_id in evidence_ids:
            if evidence_id in self.unsupported:
                continue
            source_id = self.evidence_to_source.get(evidence_id)
            # An unreachable source or one without a valid link never gets a number.
            if source_id is None or source_id not in self.sources:
                continue
            if source_id not in self.source_numbers:
                self.source_numbers[source_id] = len(self.source_numbers) + 1
            numbers.add(self.source_numbers[source_id])
        return sorted(numbers)

    def cite(self, evidence_ids: list[str]) -> str:
        return "".join(f"[{n}]" for n in self.numbers_for(evidence_ids))


def build_citation_map(state: ResearchState) -> CitationMap:
    cmap = CitationMap()
    for evidence in state["evidence"]:
        cmap.evidence_to_source[evidence.id] = evidence.source_id
    for source in state["sources"]:
        if source.accessible and is_valid_source_link(source.url or source.doi):
            cmap.sources[source.id] = source
    cmap.unsupported = {
        c.evidence_id
        for c in check_evidence_quotes(state["evidence"], state["sources"])
        if c.status == "missing"
    }
    return cmap


def strip_invalid_citations(text: str, valid: set[int]) -> str:
    """Remove [n] markers the model invented."""
    return re.sub(r"\[(\d+)\]", lambda m: m.group(0) if int(m.group(1)) in valid else "", text)


# ---------- sections built by code ----------
def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


_END = ".;:!?"


def with_cite(text: str, marks: str) -> str:
    """Put the [n] markers inside the sentence, before its final punctuation.

    "text. [1]" would read as an uncited sentence followed by a stray marker.
    """
    text = text.strip()
    if not marks:
        return text
    end = ""
    while text and text[-1] in _END:
        end = text[-1] + end
        text = text[:-1].rstrip()
    return f"{text} {marks}{end}"


def render_findings(analysis: Analysis, cmap: CitationMap, t: Titles) -> str:
    if not analysis.findings:
        return t["none"]
    return "\n".join(
        f"- {with_cite(clean_finding(f.text), cmap.cite(f.evidence_ids))}"
        for f in analysis.findings
    )


def render_table(table: ComparisonTable | None, cmap: CitationMap, t: Titles) -> str:
    """Each value carries its own [n]; without per-cell ids they go in a last column."""
    if table is None or not table.rows:
        return t["none"]
    per_cell = len(table.cell_citations) == len(table.rows)
    width = len(table.columns)
    header = [_cell(c) for c in table.columns] + ([] if per_cell else [t["sources"]])
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for index, row in enumerate(table.rows):
        cells = [_cell(value) for value in row]
        cells += ["—"] * (width - len(cells))
        cells = cells[:width]
        if per_cell:
            for column, ids in enumerate(table.cell_citations[index][:width]):
                marks = cmap.cite(ids)
                if marks:
                    cells[column] = f"{cells[column]} {marks}"
        else:
            ids = table.row_citations[index] if index < len(table.row_citations) else []
            cells.append(cmap.cite(ids) or "—")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def render_unknowns_and_conflicts(analysis: Analysis, cmap: CitationMap, t: Titles) -> str:
    parts = [f"### {t['unknown_h']}"]
    parts += [f"- {clean_finding(u)}" for u in analysis.unknowns] or [t["none"]]
    parts.append(f"\n### {t['conflict_h']}")
    if not analysis.contradictions:
        parts.append(t["none"])
    for c in analysis.contradictions:
        parts.append(
            f"- **{clean_finding(c.topic)}**: "
            f"{with_cite(clean_finding(c.note), cmap.cite(c.evidence_ids))}"
        )
    return "\n".join(parts)


def unreachable_items(state: ResearchState) -> list[str]:
    """Sources the Reader could not open (FR-08), with the reason when known."""
    items: list[str] = []
    for source in state["sources"]:
        if not source.accessible:
            label = source.url or source.doi or source.id
            items.append(f"{label} — {source.error}" if source.error else label)
    return items


def render_unreachable(state: ResearchState, t: Titles) -> str:
    items = unreachable_items(state)
    return "\n".join(f"- {item}" for item in items) if items else t["none"]


def render_references(cmap: CitationMap) -> str:
    lines: list[str] = []
    for source_id, n in sorted(cmap.source_numbers.items(), key=lambda kv: kv[1]):
        source = cmap.sources[source_id]
        link = source.url or (f"https://doi.org/{source.doi}" if source.doi else "")
        title = source.title or link or source_id
        lines.append(f"[{n}] {title}" + (f" — {link}" if link else ""))
    return "\n".join(lines) or "—"


def render_method(state: ResearchState, cmap: CitationMap, lang: str) -> str:
    plan = state["plan"]
    n_sub = len(plan.sub_questions) if plan else 0
    n_src, n_ev = len(cmap.source_numbers), len(state["evidence"])
    if lang == "en":
        return (
            f"The question was split into {n_sub} sub-questions; {n_src} sources were cited, "
            f"based on {n_ev} extracted evidence snippets."
        )
    return f"Soru {n_sub} alt soruya bölündü; {n_ev} kanıt parçasına dayanarak {n_src} kaynak atıf aldı."


# ---------- sections written by the LLM ----------
async def _llm_text(ctx: AgentContext, system_file: str, user: str) -> str:
    system = (PROMPT_DIR / system_file).read_text(encoding="utf-8")
    result = await ctx.llm.complete(role="writer", system=system, prompt=user, cache_system=True)
    return str(result).strip()


def to_report(markdown: str, summary: str, cmap: CitationMap, state: ResearchState) -> Report:
    citations = [
        Citation(n=n, source_id=source_id)
        for source_id, n in sorted(cmap.source_numbers.items(), key=lambda kv: kv[1])
    ]
    return Report(
        markdown=markdown,
        summary=summary,
        citations=citations,
        inaccessible_sources=[s.url or s.id for s in state["sources"] if not s.accessible],
        partial=not citations,
    )


async def run_v1(state: ResearchState, ctx: AgentContext) -> dict[str, Any]:
    lang = normalize_lang(state["params"].lang)
    t = TITLES[lang]
    analysis = state["analysis"]
    if analysis is None:
        raise ValueError("Writer v1 needs an Analysis")
    cmap = build_citation_map(state)

    findings_md = render_findings(analysis, cmap, t)
    table_md = render_table(analysis.table, cmap, t)
    conflicts_md = render_unknowns_and_conflicts(analysis, cmap, t)
    valid = set(cmap.source_numbers.values())

    sections: list[str] = []

    async def push(markdown: str) -> None:
        sections.append(markdown)
        await emit(ctx, "report_delta", markdown=markdown + "\n")

    await push(f"# {state['question']}")

    try:
        raw = await _llm_text(
            ctx, "summary.md", f"Language: {lang}\n<findings>\n{findings_md}\n</findings>"
        )
        summary = strip_invalid_citations(clean_model_text(raw), valid)
    except BudgetExceededError:
        raise
    except Exception:
        log.exception("writer could not produce the summary")
        summary = findings_md.splitlines()[0] if findings_md else t["none"]
    await push(f"## {t['summary']}\n{summary}")

    await push(f"## {t['method']}\n{render_method(state, cmap, lang)}")
    await push(f"## {t['findings']}\n{findings_md}")
    await push(f"## {t['table']}\n{table_md}")
    await push(f"## {t['unknowns']}\n{conflicts_md}")
    await push(f"## {t['unreachable']}\n{render_unreachable(state, t)}")

    facts = (
        f"unknowns={len(analysis.unknowns)}; contradictions={len(analysis.contradictions)}; "
        f"unreachable_sources={len(unreachable_items(state))}; sources_cited={len(valid)}; "
        f"citations_removed={len(cmap.unsupported)}"
    )
    try:
        limits = await _llm_text(ctx, "limitations.md", f"Language: {lang}\n<facts>{facts}</facts>")
        limits = as_bullets(clean_model_text(re.sub(r"\[\d+\]", "", limits)))
    except BudgetExceededError:
        raise
    except Exception:
        log.exception("writer could not produce the limitations")
        limits = limits_fallback(
            lang,
            unknowns=len(analysis.unknowns),
            contradictions=len(analysis.contradictions),
            unreachable=len(unreachable_items(state)),
            sources=len(valid),
        )
    await push(f"## {t['limits']}\n{limits}")

    # The bibliography comes last: numbers are final once every section is written.
    await push(f"## {t['refs']}\n{render_references(cmap)}")

    return {"report": to_report("\n\n".join(sections) + "\n", summary, cmap, state)}
