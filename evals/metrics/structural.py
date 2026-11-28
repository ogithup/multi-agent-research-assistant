"""LLM çağırmadan hesaplanan rapor metrikleri.

- citation_integrity: metindeki her [n] kaynakçada var mı? (NFR-08'in yerel öncülü)
- uncited_numeric_ratio: sayı içeren cümlelerden kaçında [n] yok? (FR-12)
- orphan_references: kaynakçada olup metinde hiç atıf almayanlar
- term_coverage: beklenen terimlerin (ör. LFW, IJB-C) raporda geçme oranı
- section_coverage: beklenen başlıkların varlığı
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

_CITE = re.compile(r"\[(\d{1,3})\]")
_BIB_HEADING = re.compile(
    r"^#{1,6}\s*(Kaynakça|Kaynaklar|References|Bibliography)\s*$", re.IGNORECASE | re.MULTILINE
)
_BIB_ENTRY = re.compile(r"^\s*(?:[-*]\s*)?\[(\d{1,3})\]\s*(.+)$", re.MULTILINE)
_URL = re.compile(r"https?://\S+|10\.\d{4,9}/\S+")
_NUMBER = re.compile(r"(?<![\[\w])\d+(?:[.,]\d+)?\s*(?:%|ms|M|B|GFLOPs?|MFLOPs?|x)?(?![\]\w])")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(slots=True)
class StructuralScores:
    citation_count: int = 0
    reference_count: int = 0
    citation_integrity: float = 0.0
    references_with_link: float = 0.0
    orphan_references: list[int] = field(default_factory=list)
    dangling_citations: list[int] = field(default_factory=list)
    numeric_sentences: int = 0
    uncited_numeric_ratio: float = 0.0
    term_coverage: float | None = None
    missing_terms: list[str] = field(default_factory=list)
    section_coverage: float | None = None
    missing_sections: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def split_body_and_bibliography(markdown: str) -> tuple[str, str]:
    m = _BIB_HEADING.search(markdown)
    if not m:
        return markdown, ""
    return markdown[: m.start()], markdown[m.end() :]


def score_report(markdown: str, expected: dict[str, Any] | None = None) -> StructuralScores:
    expected = expected or {}
    body, bib = split_body_and_bibliography(markdown)
    s = StructuralScores()

    cited = [int(n) for n in _CITE.findall(body)]
    refs = {int(n): text for n, text in _BIB_ENTRY.findall(bib)}
    s.citation_count, s.reference_count = len(cited), len(refs)
    uniq = set(cited)
    s.dangling_citations = sorted(n for n in uniq if n not in refs)
    s.orphan_references = sorted(n for n in refs if n not in uniq)
    s.citation_integrity = (len(uniq) - len(s.dangling_citations)) / len(uniq) if uniq else 0.0
    s.references_with_link = (
        sum(1 for t in refs.values() if _URL.search(t)) / len(refs) if refs else 0.0
    )

    numeric = uncited = 0
    for sent in _SENT_SPLIT.split(body):
        stripped = sent.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _NUMBER.search(_CITE.sub("", stripped)):
            numeric += 1
            if not _CITE.search(stripped):
                uncited += 1
    s.numeric_sentences = numeric
    s.uncited_numeric_ratio = uncited / numeric if numeric else 0.0

    if terms := expected.get("required_terms"):
        low = markdown.lower()
        s.missing_terms = [t for t in terms if t.lower() not in low]
        s.term_coverage = 1 - len(s.missing_terms) / len(terms)
    if sections := expected.get("required_sections"):
        heads = {h.strip().lower() for h in re.findall(r"^#{1,6}\s*(.+)$", markdown, re.MULTILINE)}
        s.missing_sections = [x for x in sections if x.lower() not in heads]
        s.section_coverage = 1 - len(s.missing_sections) / len(sections)
    return s
