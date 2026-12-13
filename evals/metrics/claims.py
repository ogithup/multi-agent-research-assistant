"""Rapordaki iddiaları ve atıflarını çıkarır (LLM gerektirmez).

İddia = gövdedeki (Kaynakça hariç) bir cümle ya da tablo satırı. Başlıklar, tablo
başlık/ayraç satırları ve çok kısa parçalar iddia sayılmaz.

- citation_recall: iddiaların kaçında en az bir [n] var? (FR-12, NFR-07'nin "recall" yarısı)
- claims_with_citations(): (iddia, [n, ...]) çiftleri; precision ve faithfulness bunları
  kaynak metnine karşı yargılar.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from evals.metrics.structural import split_body_and_bibliography

_CITE = re.compile(r"\[(\d{1,3})\]")
_CITE_GROUP = re.compile(r"\s*(?:\[\d{1,3}\]\s*)+")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=\S)")
# Bunlarla biten parça cümle sonu değildir ("vs. TCP", "Fig. 3", "et al. 2023").
_ABBREV = re.compile(
    r"(?:\b(?:vs|e\.g|i\.e|et al|fig|tab|eq|no|vol|pp|ör|bkz|vb|vd|yak|sf|dr|prof)\.|\b[A-Z]\.)$",
    re.IGNORECASE,
)
_TABLE_SEP = re.compile(r"^\|?\s*:?-{2,}")
_WORD = re.compile(r"\w+", re.UNICODE)
MIN_CLAIM_WORDS = 4


@dataclass(slots=True)
class Claim:
    text: str  # atıf işaretleri temizlenmiş hali
    citations: list[int] = field(default_factory=list)
    raw: str = ""


def _clean(text: str) -> str:
    text = _CITE_GROUP.sub(" ", text)
    text = re.sub(r"[*_`]+", "", text)  # markdown vurgu işaretleri
    text = re.sub(r"\s+", " ", text)
    return re.sub(r"\s+([.,;:!?])", r"\1", text).strip(" -|")


def _cites(text: str) -> list[int]:
    return list(dict.fromkeys(int(n) for n in _CITE.findall(text)))


def extract_claims(markdown: str) -> list[Claim]:
    body, _ = split_body_and_bibliography(markdown)
    claims: list[Claim] = []
    table_header_pending = False
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            table_header_pending = False
            continue
        if stripped.startswith("|"):
            if _TABLE_SEP.match(stripped):
                continue
            # Ayraçtan önceki ilk satır tablo başlığıdır.
            if not table_header_pending:
                table_header_pending = True
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            text = _clean(" | ".join(c for c in cells if c))
            if len(_WORD.findall(text)) >= 2:
                claims.append(Claim(text=text, citations=_cites(stripped), raw=stripped))
            continue
        table_header_pending = False
        stripped = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", stripped)  # liste işaretleri
        # "metin. [1]" gibi cümle sonrası atıflar önceki cümleye aittir.
        parts = _SENT_SPLIT.split(stripped)
        merged: list[str] = []
        for part in parts:
            if merged and (_CITE_GROUP.fullmatch(part) or _ABBREV.search(merged[-1])):
                merged[-1] += " " + part
                continue
            lead = _CITE_GROUP.match(part) if merged else None
            if lead and lead.group().strip():
                merged[-1] += " " + lead.group().strip()
                part = part[lead.end() :]
            merged.append(part)
        for part in merged:
            text = _clean(part)
            if len(_WORD.findall(text)) < MIN_CLAIM_WORDS:
                continue
            claims.append(Claim(text=text, citations=_cites(part), raw=part))
    return claims


def citation_recall(claims: list[Claim]) -> float | None:
    """Atıflı iddia oranı; iddia yoksa None."""
    if not claims:
        return None
    return sum(1 for c in claims if c.citations) / len(claims)


def claims_with_citations(claims: list[Claim]) -> list[Claim]:
    return [c for c in claims if c.citations]
