"""Critic ajanı (S3-MA-1): Analyst'in iddialarını kanıtlarına karşı denetler.

Önce kod kontrol eder (ucuz, kesin): alıntı kaynakta var mı, iddiadaki sayı alıntıda var mı.
Sonra LLM anlamı denetler ve eksik bilgiyi (gap) bulur. Karar kodla verilir:

  eksik bilgi + arama sorgusu var -> need_evidence (graph yeniden arar)
  desteksiz iddia var             -> reanalyze     (Analyst tekrar çalışır)
  aksi halde                      -> approve
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.agents.base import AgentContext
from app.agents.critic.schemas import CriticOutput
from app.agents.writer.citations import quote_in_source
from app.llm.gateway import BudgetExceededError
from app.orchestrator.contracts import (
    Analysis,
    ComparisonTable,
    Critique,
    CritiqueVerdict,
    Evidence,
    Source,
)
from app.orchestrator.registry import register_agent
from app.orchestrator.state import ResearchState

log = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"
MAX_CLAIMS = 25  # LLM'e en fazla bu kadar bulgu gider (maliyet kontrolü)
MAX_QUOTES_PER_CLAIM = 3
MAX_QUOTE_CHARS = 500
MAX_GAPS = 4
MAX_QUERIES = 6  # graph en fazla 6 sorgu arar (3 x 2)
MAX_UNSUPPORTED = 8

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_GROUPED = re.compile(r"[1-9]\d{0,2}(?:(?:\.\d{3})+|(?:,\d{3})+)")  # 10.000 / 1,200,000
_MESSAGES = {
    "tr": {
        "no_evidence": "kanıtsız iddia",
        "quote_missing": "alıntı kaynağında bulunamadı",
        "number": "sayı kanıtta yok: {token}",
        "llm": "kanıt iddiayı desteklemiyor: {reason}",
    },
    "en": {
        "no_evidence": "claim has no evidence",
        "quote_missing": "quote not found in its source",
        "number": "number is not in the cited evidence: {token}",
        "llm": "evidence does not support the claim: {reason}",
    },
}


# ---------- sayı kontrolü ----------
def _readings(token: str) -> set[Decimal]:
    """Sayının olası değerleri. "10.000" Türkçede on bin, İngilizcede on olabilir."""
    texts = [token.replace(",", ".")]  # 99,73 -> 99.73
    if _GROUPED.fullmatch(token):
        texts.append(token.replace(".", "").replace(",", ""))  # 1.200 / 1,200 -> 1200
    values = set()
    for text in texts:
        try:
            values.add(Decimal(text).normalize())
        except InvalidOperation:
            continue
    return values


def _all_numbers(text: str) -> set[Decimal]:
    return {v for token in _NUMBER.findall(text) for v in _readings(token)}


def _checkable_numbers(claim: str) -> list[tuple[str, set[Decimal]]]:
    """İddiadaki kontrol edilecek sayılar. Tek haneli tam sayılar (ör. '2 model') atlanır."""
    found = []
    for token in _NUMBER.findall(claim):
        values = _readings(token)
        if not values:
            continue
        if len(token) < 2 and "." not in token and "," not in token:
            continue
        found.append((token, values))
    return found


def missing_numbers(claim: str, quotes: list[str]) -> list[str]:
    """İddiada geçen ama hiçbir alıntıda olmayan sayılar."""
    have: set[Decimal] = set()
    for quote in quotes:
        have |= _all_numbers(quote)
    return [token for token, values in _checkable_numbers(claim) if not values & have]


# ---------- kod ile denetim ----------
@dataclass
class Claim:
    id: str
    text: str
    evidence: list[Evidence]  # alıntısı kaynakta doğrulanabilen kanıtlar
    problems: list[str] = field(default_factory=list)


def _quote_is_missing(ev: Evidence, sources: dict[str, Source]) -> bool:
    """Kaynak metni varsa ve alıntı onda yoksa True. Kaynak metni yoksa doğrulanamaz: False."""
    source = sources.get(ev.source_id)
    if source is None or not source.content:
        return False
    return not quote_in_source(ev.quote, source.content)


def _usable_evidence(
    evidence_ids: list[str], evidence: dict[str, Evidence], sources: dict[str, Source]
) -> tuple[list[Evidence], list[Evidence]]:
    """(atıf yapılan kanıtlar, bunlardan alıntısı kaynakta çürütülmemiş olanlar)."""
    cited = [evidence[i] for i in evidence_ids if i in evidence]
    return cited, [e for e in cited if not _quote_is_missing(e, sources)]


def _problems_for(
    text: str, cited: list[Evidence], good: list[Evidence], msg: dict[str, str]
) -> list[str]:
    if not cited:
        return [msg["no_evidence"]]
    if not good:
        return [msg["quote_missing"]]
    return [msg["number"].format(token=t) for t in missing_numbers(text, [e.quote for e in good])]


def _cell_ids(table: ComparisonTable, row: int, col: int) -> list[str]:
    if row < len(table.cell_citations) and col < len(table.cell_citations[row]):
        return table.cell_citations[row][col]
    return table.row_citations[row] if row < len(table.row_citations) else []


def review_analysis(
    analysis: Analysis,
    evidence: dict[str, Evidence],
    sources: dict[str, Source],
    lang: str,
) -> tuple[list[Claim], list[str]]:
    """(LLM'e gidecek bulgular, kodun bulduğu sorunlu iddialar)."""
    msg = _MESSAGES.get(lang, _MESSAGES["tr"])
    claims: list[Claim] = []
    problems: list[str] = []

    for i, finding in enumerate(analysis.findings[:MAX_CLAIMS], 1):
        cited, good = _usable_evidence(finding.evidence_ids, evidence, sources)
        claims.append(Claim(id=f"f{i}", text=finding.text, evidence=good))
        found = _problems_for(finding.text, cited, good, msg)
        problems += [f'"{finding.text}" - {p}' for p in found]

    table = analysis.table
    if table is not None:
        for r, row in enumerate(table.rows):
            for c, value in enumerate(row[1:], 1):
                if not _checkable_numbers(value):
                    continue  # sayı içermeyen hücre ("—", metin) kontrol edilmez
                column = table.columns[c] if c < len(table.columns) else str(c)
                cited, good = _usable_evidence(_cell_ids(table, r, c), evidence, sources)
                label = f"{row[0]} / {column} = {value}"
                problems += [f'"{label}" - {p}' for p in _problems_for(value, cited, good, msg)]
    return claims, problems


# ---------- LLM denetimi ----------
def _clip(text: str) -> str:
    return text[:MAX_QUOTE_CHARS].replace("</", "<\\/")


def _render_claims(claims: list[Claim]) -> str:
    parts = []
    for c in claims:
        quotes = "\n".join(
            f'<evidence id="{e.id}">{_clip(e.quote)}</evidence>'
            for e in c.evidence[:MAX_QUOTES_PER_CLAIM]
        )
        parts.append(f'<claim id="{c.id}">\n{_clip(c.text)}\n{quotes}\n</claim>')
    return "\n".join(parts)


def _sub_questions(state: ResearchState) -> str:
    plan = state.get("plan")
    lines = [f"- {sq.text}" for sq in plan.sub_questions] if plan else []
    return "\n".join(lines) or "- (none)"


def _clean(items: list[str], limit: int) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        text = item.strip()
        if text:
            seen.setdefault(text, None)
    return list(seen)[:limit]


def decide(
    unsupported: list[str], gaps: list[str], queries: list[str], previous: Critique | None
) -> CritiqueVerdict:
    """Karar kodla verilir. Aynı sorgularla tekrar aramak işe yaramaz: o zaman aranmaz."""
    if previous is not None and set(previous.followup_queries) == set(queries):
        queries = []
    if gaps and queries:
        return CritiqueVerdict.NEED_EVIDENCE
    if unsupported:
        return CritiqueVerdict.REANALYZE
    return CritiqueVerdict.APPROVE


@register_agent("critic")
class CriticAgent:
    name = "critic"

    async def run(self, state: ResearchState, ctx: AgentContext) -> dict[str, Any]:
        round_ = state.get("critic_rounds", 0) + 1
        analysis = state.get("analysis")
        if analysis is None or not (analysis.findings or analysis.table):
            return {"critique": Critique(round=round_, verdict=CritiqueVerdict.APPROVE)}

        lang = state["params"].lang
        evidence = {e.id: e for e in state["evidence"]}
        sources = {s.id: s for s in state["sources"]}
        claims, problems = review_analysis(analysis, evidence, sources, lang)

        output = CriticOutput()
        reviewable = [c for c in claims if c.evidence]
        if reviewable:
            prompt = (
                f"Output language: {lang}\n"
                f"Question: {state['question']}\n"
                f"Sub-questions:\n{_sub_questions(state)}\n"
                "Unknowns the analyst already lists:\n"
                + ("\n".join(f"- {u}" for u in analysis.unknowns) or "- (none)")
                + f"\n\nClaims:\n{_render_claims(reviewable)}"
            )
            try:
                raw = await ctx.llm.complete(
                    role="critic",
                    system=PROMPT_PATH.read_text(encoding="utf-8"),
                    prompt=prompt,
                    schema=CriticOutput,
                    cache_system=True,
                )
                output = raw if isinstance(raw, CriticOutput) else CriticOutput.model_validate(raw)
            except BudgetExceededError:
                raise  # biten bütçe işi durdurur
            except Exception:  # LLM yoksa kodun bulduğu sorunlarla devam edilir
                log.exception("critic LLM çağrısı başarısız")

        known = {c.id: c for c in claims}
        msg = _MESSAGES.get(lang, _MESSAGES["tr"])
        for check in output.checks:
            claim = known.get(check.claim_id)
            if claim is not None and check.verdict == "unsupported":
                reason = check.reason or "-"
                problems.append(f'"{claim.text}" - {msg["llm"].format(reason=reason)}')

        unsupported = _clean(problems, MAX_UNSUPPORTED)
        gaps = _clean(output.gaps, MAX_GAPS)
        queries = _clean(output.followup_queries, MAX_QUERIES)
        verdict = decide(unsupported, gaps, queries, state.get("critique"))
        critique = Critique(
            round=round_,
            verdict=verdict,
            gaps=gaps,
            unsupported_claims=unsupported,
            followup_queries=queries if verdict == CritiqueVerdict.NEED_EVIDENCE else [],
        )
        return {"critique": critique}
