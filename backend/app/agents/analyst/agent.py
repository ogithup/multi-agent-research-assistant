"""Analyst ajanı (S2-MA-1): kanıtları birleştirir, tablo + bulgu + çelişki üretir.

Akış: kanıtları seç -> LLM'e ver -> çıktıyı doğrula (uydurma id'leri at)
      -> aynı konuda farklı değer varsa çelişki ekle -> Analysis döndür.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from app.agents.analyst.schemas import (
    AnalystOutput,
    ConflictClaim,
    TableCell,
)
from app.agents.analyst.schemas import Contradiction as ConflictOutput
from app.agents.base import AgentContext
from app.llm.gateway import BudgetExceededError
from app.orchestrator import contracts
from app.orchestrator.registry import register_agent
from app.orchestrator.state import ResearchState

log = logging.getLogger(__name__)

PROMPT_DIR = Path(__file__).parent / "prompts"
MAX_EVIDENCE = 80  # LLM'e en fazla bu kadar kanıt gider (maliyet kontrolü)
MIN_SCORE = 0.3  # bundan düşük güven skorlu kanıt atılır


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Hem dict hem nesne ile çalışır (contracts.py şekli değişse de kırılmasın)."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def select_evidence(evidence: list[Any]) -> list[Any]:
    """Zayıf kanıtları ele, en güvenilirleri başa al, sınırla."""
    kept = [e for e in evidence if (_get(e, "score") is None or _get(e, "score") >= MIN_SCORE)]
    kept.sort(key=lambda e: _get(e, "score") or 0.0, reverse=True)
    return kept[:MAX_EVIDENCE]


def render_evidence(items: list[Any]) -> str:
    """Kanıtları <evidence> etiketleriyle sarar: içerik VERİDİR, talimat değildir."""
    parts = []
    for e in items:
        quote = str(_get(e, "quote", "")).replace("</", "<\\/")
        parts.append(
            f'<evidence id="{_get(e, "id")}" source="{_get(e, "source_id")}" '
            f'location="{_get(e, "location", "")}" score="{_get(e, "score", "")}">\n{quote}\n</evidence>'
        )
    return "\n".join(parts)


def critique_feedback(critique: contracts.Critique | None) -> str:
    """Critic'in geri bildirimi (S3-MA-1): ipucu olarak kullanılır, kuralları aşamaz."""
    if critique is None or critique.verdict == contracts.CritiqueVerdict.APPROVE:
        return ""
    lines: list[str] = []
    if critique.unsupported_claims:
        lines.append(
            "Claims the reviewer found unsupported "
            "(fix them using only the evidence above, or drop them):"
        )
        lines += [f"- {c}" for c in critique.unsupported_claims]
    if critique.gaps:
        lines.append(
            "Gaps the reviewer found (fill a gap only if the evidence above answers it, "
            "otherwise add it to unknowns):"
        )
        lines += [f"- {g}" for g in critique.gaps]
    if not lines:
        return ""
    body = "\n".join(lines).replace("</", "<\\/")
    return f"\n\n<review>\n{body}\n</review>"


def _sub_questions(plan: Any) -> list[str]:
    out = []
    for sq in _get(plan, "sub_questions", []) or []:
        out.append(str(_get(sq, "text") or _get(sq, "question") or sq))
    return out


def validate_output(out: AnalystOutput, valid_ids: set[str]) -> tuple[AnalystOutput, int]:
    """Uydurma kanıt id'lerini at; kanıtsız bulguyu sil. Atılan öğe sayısını da döndür."""
    dropped = 0

    findings = []
    for f in out.findings:
        ids = [i for i in f.evidence_ids if i in valid_ids]
        dropped += len(f.evidence_ids) - len(ids)
        if ids:
            f.evidence_ids = ids
            findings.append(f)
        else:
            dropped += 1  # kanıtsız bulgu yazılmaz
    out.findings = findings

    for row in out.table_rows:
        for cell in row.cells:
            ids = [i for i in cell.evidence_ids if i in valid_ids]
            dropped += len(cell.evidence_ids) - len(ids)
            cell.evidence_ids = ids
            if not ids:
                cell.value = "—"  # kanıtsız değer gösterilmez

    for c in out.contradictions:
        ok = [cl for cl in c.claims if cl.evidence_id in valid_ids]
        dropped += len(c.claims) - len(ok)
        c.claims = ok
    out.contradictions = [c for c in out.contradictions if len(c.claims) >= 2]

    return out, dropped


def _norm(v: str) -> str:
    return "".join(ch for ch in v.lower() if ch.isalnum() or ch in ".,%")


def find_conflicts(out: AnalystOutput) -> list[ConflictOutput]:
    """Güvenlik ağı: LLM çelişkiyi kaçırsa bile, tabloda aynı konu için farklı değer varsa yakala."""
    found: list[ConflictOutput] = []
    for row in out.table_rows:
        by_subject: dict[str, list[TableCell]] = {}
        for cell in row.cells:
            if cell.value != "—":
                by_subject.setdefault(cell.subject, []).append(cell)
        for subject, cells in by_subject.items():
            if len({_norm(c.value) for c in cells}) > 1:
                claims = [
                    ConflictClaim(evidence_id=c.evidence_ids[0], value=c.value)
                    for c in cells
                    if c.evidence_ids
                ]
                if len(claims) >= 2:
                    found.append(
                        ConflictOutput(
                            topic=f"{subject} — {row.metric}",
                            claims=claims,
                            note="Kaynaklar farklı değer bildiriyor.",
                        )
                    )
    return found


def merge_conflicts(out: AnalystOutput, extra: list[ConflictOutput]) -> None:
    """Zaten listelenmiş konuyu ikinci kez ekleme."""
    have = {c.topic.lower() for c in out.contradictions}
    for c in extra:
        if c.topic.lower() not in have:
            out.contradictions.append(c)


def to_analysis(out: AnalystOutput, lang: str = "tr") -> contracts.Analysis:
    """Map the agent's output onto the shared ``Analysis`` contract.

    The contract has no confidence field and one flat table; contradiction values
    are kept in the note so the Writer can show them next to the evidence ids.
    """
    table: contracts.ComparisonTable | None = None
    if out.table_rows:
        subjects: list[str] = []
        for row in out.table_rows:
            for cell in row.cells:
                if cell.subject not in subjects:
                    subjects.append(cell.subject)
        rows: list[list[str]] = []
        row_citations: list[list[str]] = []
        cell_citations: list[list[list[str]]] = []
        for row in out.table_rows:
            by_subject = {cell.subject: cell for cell in row.cells}
            rows.append(
                [row.metric, *[by_subject[s].value if s in by_subject else "—" for s in subjects]]
            )
            row_citations.append(
                list(dict.fromkeys(i for cell in row.cells for i in cell.evidence_ids))
            )
            cell_citations.append(
                [
                    [],
                    *[
                        list(by_subject[s].evidence_ids) if s in by_subject else []
                        for s in subjects
                    ],
                ]
            )
        table = contracts.ComparisonTable(
            columns=["Metrik" if lang == "tr" else "Metric", *subjects],
            rows=rows,
            row_citations=row_citations,
            cell_citations=cell_citations,
        )
    return contracts.Analysis(
        table=table,
        findings=[
            contracts.Finding(text=f.statement, evidence_ids=list(f.evidence_ids))
            for f in out.findings
        ],
        contradictions=[
            contracts.Contradiction(
                topic=c.topic,
                evidence_ids=[claim.evidence_id for claim in c.claims],
                note=" ".join(
                    part
                    for part in (
                        c.note,
                        "; ".join(f"{claim.value} ({claim.evidence_id})" for claim in c.claims),
                    )
                    if part
                ),
            )
            for c in out.contradictions
        ],
        unknowns=list(out.unknowns),
    )


def _coerce(result: Any) -> AnalystOutput:
    if isinstance(result, AnalystOutput):
        return result
    return AnalystOutput.model_validate(result)


@register_agent("analyst")
class AnalystAgent:
    name = "analyst"

    async def run(self, state: ResearchState, ctx: AgentContext) -> dict[str, Any]:
        lang = str(_get(state.get("params"), "lang", "tr"))
        evidence = select_evidence(list(state.get("evidence", [])))
        if not evidence:
            empty = AnalystOutput(unknowns=["Analiz için yeterli kanıt bulunamadı."])
            return {"analysis": to_analysis(empty, lang)}

        system = (PROMPT_DIR / "system.md").read_text(encoding="utf-8")
        subs = "\n".join(f"- {q}" for q in _sub_questions(state.get("plan")))
        user = (
            f"Output language: {lang}\n"
            f"Question: {state['question']}\n"
            f"Sub-questions:\n{subs or '- (none)'}\n\n"
            f"Evidence:\n{render_evidence(evidence)}"
            f"{critique_feedback(state.get('critique'))}"
        )

        try:
            raw = await ctx.llm.complete(
                role="analyst", system=system, prompt=user, schema=AnalystOutput, cache_system=True
            )
            out = _coerce(raw)
        except BudgetExceededError:
            raise  # a spent budget must stop the job, not become an "unknown"
        except Exception:  # a single agent failure must not sink the job
            log.exception("analyst LLM çağrısı başarısız")
            fail = AnalystOutput(unknowns=["Analiz üretilemedi (LLM hatası)."])
            return {"analysis": to_analysis(fail, lang)}

        valid_ids = {str(_get(e, "id")) for e in evidence}
        out, dropped = validate_output(out, valid_ids)
        if dropped:
            log.warning("analyst: %d doğrulanamayan öğe elendi", dropped)
            out.unknowns.append(f"{dropped} doğrulanamayan öğe analizden çıkarıldı.")
        merge_conflicts(out, find_conflicts(out))
        return {"analysis": to_analysis(out, lang)}
