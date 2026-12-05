"""Writer v1 (S2-MA-2): Analysis'ten rapor yazar ve bölüm bölüm report_delta yayınlar.

Tasarım: sayılar, tablo ve kaynakça LLM'e BIRAKILMAZ; koddan üretilir (uydurma riski sıfır).
LLM sadece Özet ve Sınırlılıklar'ı yazar. Her bölüm bitince bir report_delta olayı gider.
"""
from __future__ import annotations

import inspect
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.agents.base import AgentContext
from app.agents.writer.citations import is_valid_source_link
from app.orchestrator.contracts import Citation, Report
from app.orchestrator.state import ResearchState

log = logging.getLogger(__name__)
PROMPT_DIR = Path(__file__).parent / "prompts"

TITLES = {
    "tr": {
        "summary": "Özet", "method": "Yöntem", "findings": "Bulgular",
        "table": "Karşılaştırma Tablosu", "unknowns": "Bilinmeyenler ve Çelişkiler",
        "unreachable": "Erişilemeyen Kaynaklar", "limits": "Sınırlılıklar",
        "refs": "Kaynakça", "none": "Yok.", "metric": "Metrik",
        "conf": "güven", "unknown_h": "Bilinmeyenler", "conflict_h": "Çelişkiler",
    },
    "en": {
        "summary": "Summary", "method": "Method", "findings": "Findings",
        "table": "Comparison Table", "unknowns": "Unknowns and Contradictions",
        "unreachable": "Unreachable Sources", "limits": "Limitations",
        "refs": "References", "none": "None.", "metric": "Metric",
        "conf": "confidence", "unknown_h": "Unknowns", "conflict_h": "Contradictions",
    },
}


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


# ---------- atıf numaralandırma ----------
@dataclass
class CitationMap:
    source_numbers: dict[str, int] = field(default_factory=dict)  # source_id -> n
    evidence_to_source: dict[str, str] = field(default_factory=dict)
    sources: dict[str, Any] = field(default_factory=dict)  # source_id -> kaynak nesnesi

    def numbers_for(self, evidence_ids: list[str]) -> list[int]:
        nums: set[int] = set()
        for eid in evidence_ids:
            sid = self.evidence_to_source.get(eid)
            if sid is None or sid not in self.sources:  # erişilemeyen/geçersiz linkli kaynak atıf almaz
                continue
            if sid not in self.source_numbers:
                self.source_numbers[sid] = len(self.source_numbers) + 1
            nums.add(self.source_numbers[sid])
        return sorted(nums)

    def cite(self, evidence_ids: list[str]) -> str:
        return "".join(f"[{n}]" for n in self.numbers_for(evidence_ids))


def build_citation_map(state: ResearchState) -> CitationMap:
    cmap = CitationMap()
    for e in state.get("evidence", []):
        cmap.evidence_to_source[str(_get(e, "id"))] = str(_get(e, "source_id"))
    for s in state.get("sources", []):
        usable = _get(s, "accessible", True) and is_valid_source_link(_get(s, "url") or _get(s, "doi"))
        if usable:
            cmap.sources[str(_get(s, "id"))] = s
    return cmap


def strip_invalid_citations(text: str, valid: set[int]) -> str:
    """LLM'in uydurduğu [n] işaretlerini siler."""
    return re.sub(r"\[(\d+)\]", lambda m: m.group(0) if int(m.group(1)) in valid else "", text)


# ---------- koddan üretilen bölümler ----------
def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_findings(findings: list[Any], cmap: CitationMap, t: dict) -> str:
    if not findings:
        return t["none"]
    lines = []
    for f in findings:
        marks = cmap.cite(list(_get(f, "evidence_ids", [])))
        lines.append(f"- {_get(f, 'statement')} {marks} _({t['conf']}: {_get(f, 'confidence', 'medium')})_")
    return "\n".join(lines)


def render_table(rows: list[Any], cmap: CitationMap, t: dict) -> str:
    if not rows:
        return t["none"]
    subjects: list[str] = []
    for r in rows:
        for c in _get(r, "cells", []):
            s = _get(c, "subject")
            if s not in subjects:
                subjects.append(s)
    head = "| " + " | ".join([t["metric"], *[_cell(s) for s in subjects]]) + " |"
    sep = "|" + "---|" * (len(subjects) + 1)
    body = []
    for r in rows:
        cells = {}
        for c in _get(r, "cells", []):
            marks = cmap.cite(list(_get(c, "evidence_ids", [])))
            cells.setdefault(_get(c, "subject"), f"{_get(c, 'value')} {marks}".strip())
        body.append("| " + " | ".join([_cell(_get(r, "metric")), *[_cell(cells.get(s, "—")) for s in subjects]]) + " |")
    return "\n".join([head, sep, *body])


def render_unknowns_and_conflicts(analysis: Any, cmap: CitationMap, t: dict) -> str:
    unknowns = list(_get(analysis, "unknowns", []) or [])
    conflicts = list(_get(analysis, "contradictions", []) or [])
    parts = [f"### {t['unknown_h']}"]
    parts += [f"- {u}" for u in unknowns] or [t["none"]]
    parts.append(f"\n### {t['conflict_h']}")
    if not conflicts:
        parts.append(t["none"])
    for c in conflicts:
        claims = _get(c, "claims", [])
        detail = "; ".join(
            f"{_get(cl, 'value')} {cmap.cite([_get(cl, 'evidence_id')])}".strip() for cl in claims
        )
        note = _get(c, "note", "")
        parts.append(f"- **{_get(c, 'topic')}**: {detail}. {note}".strip())
    return "\n".join(parts)


def unreachable_items(state: ResearchState) -> list[str]:
    """Erişilemeyen kaynaklar (FR-08): accessible=False olan kaynaklar + reader hata kayıtları."""
    items = []
    for s in state.get("sources", []):
        if not _get(s, "accessible", True):
            items.append(str(_get(s, "url") or _get(s, "doi") or _get(s, "id")))
    for err in state.get("errors", []):
        if _get(err, "agent") not in ("reader", "searcher"):
            continue
        url = _get(err, "url") or _get(err, "source") or ""
        reason = _get(err, "message") or _get(err, "error") or ""
        text = f"{url} — {reason}".strip(" —")
        if text:
            items.append(text)
    return items


def render_unreachable(state: ResearchState, t: dict) -> str:
    items = unreachable_items(state)
    return "\n".join(f"- {i}" for i in items) if items else t["none"]


def render_references(cmap: CitationMap) -> str:
    lines = []
    for sid, n in sorted(cmap.source_numbers.items(), key=lambda kv: kv[1]):
        s = cmap.sources.get(sid)
        title = _get(s, "title", sid) if s is not None else sid
        link = (_get(s, "url") or (f"https://doi.org/{_get(s, 'doi')}" if _get(s, "doi") else "")) if s is not None else ""
        lines.append(f"[{n}] {title}" + (f" — {link}" if link else ""))
    return "\n".join(lines) or "—"


def render_method(state: ResearchState, cmap: CitationMap, lang: str) -> str:
    n_sub = len(_get(state.get("plan"), "sub_questions", []) or [])
    n_src = len(cmap.source_numbers)
    n_ev = len(state.get("evidence", []))
    if lang == "en":
        return f"The question was split into {n_sub} sub-questions; {n_src} sources were cited, based on {n_ev} extracted evidence snippets."
    return f"Soru {n_sub} alt soruya bölündü; {n_ev} kanıt parçasına dayanarak {n_src} kaynak atıf aldı."


# ---------- LLM'in yazdığı bölümler ----------
async def _llm_text(ctx: AgentContext, system_file: str, user: str) -> str:
    system = (PROMPT_DIR / system_file).read_text(encoding="utf-8")
    res = await ctx.llm.complete(role="writer", system=system, prompt=user)
    return str(getattr(res, "text", res)).strip()


async def _emit_delta(ctx: AgentContext, markdown: str) -> None:
    """SSE sözleşmesi: event report_delta, data {"markdown": ...}."""
    emit = getattr(ctx, "emit", None)
    if emit is None:
        return
    res = emit("report_delta", {"markdown": markdown})  # KONTROL ET: orchestrator/events.py imzası (Oğuz S2-OG-1)
    if inspect.isawaitable(res):
        await res


def to_report(markdown: str, summary: str, cmap: CitationMap, state: ResearchState) -> Report:
    citations = [
        Citation(n=n, source_id=sid)
        for sid, n in sorted(cmap.source_numbers.items(), key=lambda kv: kv[1])
    ]
    inaccessible = [str(_get(s, "url") or _get(s, "id")) for s in state.get("sources", []) if not _get(s, "accessible", True)]
    return Report(
        markdown=markdown,
        summary=summary,
        citations=citations,
        inaccessible_sources=inaccessible,
        partial=not citations,
    )


async def run_v1(state: ResearchState, ctx: AgentContext) -> dict:
    lang = _get(state.get("params"), "lang", "tr")
    t = TITLES.get(lang, TITLES["tr"])
    analysis = state["analysis"]
    cmap = build_citation_map(state)

    findings_md = render_findings(list(_get(analysis, "findings", [])), cmap, t)
    table_md = render_table(list(_get(analysis, "table_rows", [])), cmap, t)
    conflicts_md = render_unknowns_and_conflicts(analysis, cmap, t)
    valid = set(cmap.source_numbers.values())

    sections: list[str] = []

    async def push(md: str) -> None:
        sections.append(md)
        await _emit_delta(ctx, md + "\n")

    await push(f"# {state['question']}")

    # Özet (LLM)
    try:
        raw = await _llm_text(ctx, "summary.md", f"Language: {lang}\n<findings>\n{findings_md}\n</findings>")
        summary = strip_invalid_citations(raw, valid)
    except Exception:  # noqa: BLE001
        log.exception("writer özet üretilemedi")
        summary = findings_md.splitlines()[0] if findings_md else t["none"]
    await push(f"## {t['summary']}\n{summary}")

    await push(f"## {t['method']}\n{render_method(state, cmap, lang)}")
    await push(f"## {t['findings']}\n{findings_md}")
    await push(f"## {t['table']}\n{table_md}")
    await push(f"## {t['unknowns']}\n{conflicts_md}")
    await push(f"## {t['unreachable']}\n{render_unreachable(state, t)}")

    # Sınırlılıklar (LLM)
    facts = (
        f"unknowns={len(_get(analysis, 'unknowns', []) or [])}; "
        f"contradictions={len(_get(analysis, 'contradictions', []) or [])}; "
        f"unreachable_sources={len(unreachable_items(state))}; sources_cited={len(valid)}"
    )
    try:
        limits = await _llm_text(ctx, "limitations.md", f"Language: {lang}\n<facts>{facts}</facts>")
        limits = re.sub(r"\[\d+\]", "", limits)
    except Exception:  # noqa: BLE001
        log.exception("writer sınırlılıklar üretilemedi")
        limits = f"- {facts}"
    await push(f"## {t['limits']}\n{limits}")

    # Kaynakça en sonda: numaralar tüm bölümler yazıldıktan sonra kesinleşir
    await push(f"## {t['refs']}\n{render_references(cmap)}")

    return {"report": to_report("\n\n".join(sections) + "\n", summary, cmap, state)}
