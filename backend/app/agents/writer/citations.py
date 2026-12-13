"""Citation helpers: [n] <-> source mapping, bibliography, link format and quote validation."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from app.orchestrator.contracts import Citation, Evidence, Source

# Matches [1] as well as grouped markers such as [1, 2].
CITATION_PATTERN = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
DOI_PATTERN = re.compile(r"10\.\d{4,9}/\S+")


@dataclass(frozen=True)
class CitationEntry:
    index: int
    source_id: str
    title: str
    url: str


def extract_citation_indices(markdown_text: str) -> list[int]:
    """Metin icinde gecen benzersiz atif numaralarini sira bozulmadan dondurur."""
    numbers = (
        int(part)
        for match in CITATION_PATTERN.finditer(markdown_text)
        for part in match.group(1).split(",")
    )
    return list(dict.fromkeys(numbers))


def is_valid_source_link(link: str | None) -> bool:
    """URL veya DOI bicimini dogrular (yalnizca bicim; erisilebilirlik kontrolu degil)."""
    if not link:
        return False
    cleaned = link.strip()
    if DOI_PATTERN.fullmatch(cleaned):
        return True
    parsed = urlparse(cleaned)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def map_citations_to_sources(
    markdown_text: str,
    sources: Sequence[Source],
) -> tuple[list[CitationEntry], list[int]]:
    """
    Metindeki [n] atiflarini 1-tabanli kaynak listesiyle esler.
    Donus: (eslesen_atiflar, gecersiz_veya_eksik_atif_numaralari)
    """
    matched: list[CitationEntry] = []
    invalid_indices: list[int] = []
    for idx in extract_citation_indices(markdown_text):
        source = sources[idx - 1] if 1 <= idx <= len(sources) else None
        link = (source.url or source.doi or "").strip() if source else ""
        if source is None or not is_valid_source_link(link):
            invalid_indices.append(idx)
            continue
        matched.append(CitationEntry(index=idx, source_id=source.id, title=source.title, url=link))
    return matched, invalid_indices


def remove_citations(markdown_text: str, indices: Sequence[int]) -> str:
    """Verilen atif numaralarini metinden siler; ayni gruptaki gecerli numaralar kalir."""
    drop = set(indices)

    def replace(match: re.Match[str]) -> str:
        keep = [n for n in (int(p) for p in match.group(1).split(",")) if n not in drop]
        return f"[{', '.join(map(str, keep))}]" if keep else ""

    return CITATION_PATTERN.sub(replace, markdown_text)


def build_bibliography(entries: Sequence[CitationEntry]) -> str:
    """Dogrulanmis atif eslesmelerinden Markdown kaynakca bolumu uretir."""
    if not entries:
        return "## Kaynakça\n- Doğrulanmış kaynak bulunamadı."
    lines = ["## Kaynakça"]
    for entry in sorted(entries, key=lambda e: e.index):
        lines.append(f"- [{entry.index}] {entry.title} — {entry.url}")
    return "\n".join(lines)


# --- S3-MA-2: alinti ve link dogrulama ---------------------------------------

_WHITESPACE = re.compile(r"\s+")
_PUNCTUATION = str.maketrans(
    {"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "\u00a0": " "}
)
NGRAM = 3
FUZZY_THRESHOLD = 0.7


def normalize_text(text: str) -> str:
    """Buyuk/kucuk harf, bosluk ve tipografik tirnak farklarini yok sayar."""
    folded = unicodedata.normalize("NFKC", text).translate(_PUNCTUATION).casefold()
    return _WHITESPACE.sub(" ", folded).strip()


def _ngrams(words: list[str]) -> set[str]:
    return {" ".join(words[i : i + NGRAM]) for i in range(len(words) - NGRAM + 1)}


def quote_in_source(quote: str, content: str, threshold: float = FUZZY_THRESHOLD) -> bool:
    """Alinti kaynak metinde var mi? Tam eslesme veya bulanik eslesme (kelime ucluleri).

    Bulanik eslesme: alintinin ardisik 3 kelimelik parcalarinin en az %70'i kaynakta varsa
    gecerlidir (bir iki kelime degismis ya da eksik olabilir). 3 kelimeden kisa alintilar
    sadece tam eslesmeyle gecer.
    """
    q = normalize_text(quote)
    c = normalize_text(content)
    if not q or not c:
        return False
    if q in c:
        return True
    q_words = q.split(" ")
    if len(q_words) < NGRAM:
        return False
    q_grams = _ngrams(q_words)
    return len(q_grams & _ngrams(c.split(" "))) / len(q_grams) >= threshold


QuoteStatus = Literal["ok", "missing", "unverifiable"]


@dataclass(frozen=True)
class QuoteCheck:
    evidence_id: str
    source_id: str
    status: QuoteStatus


def check_evidence_quotes(
    evidence: Sequence[Evidence], sources: Sequence[Source]
) -> list[QuoteCheck]:
    """Her kanitin alintisini kendi kaynaginin metniyle karsilastirir.

    ok: kaynakta var. missing: kaynak metni elimizde ama alinti yok (uydurma olabilir).
    unverifiable: kaynak bulunamadi veya metni bos, karar verilemez.
    """
    by_id = {s.id: s for s in sources}
    checks: list[QuoteCheck] = []
    for ev in evidence:
        source = by_id.get(ev.source_id)
        status: QuoteStatus
        if source is None or not source.content:
            status = "unverifiable"
        else:
            status = "ok" if quote_in_source(ev.quote, source.content) else "missing"
        checks.append(QuoteCheck(evidence_id=ev.id, source_id=ev.source_id, status=status))
    return checks


def broken_sources(sources: Sequence[Source]) -> list[Source]:
    """Erisilemeyen veya linki gecersiz kaynaklar (rapora atif almamali)."""
    return [s for s in sources if not s.accessible or not is_valid_source_link(s.url or s.doi)]


def unsupported_citation_numbers(
    citations: Sequence[Citation], evidence: Sequence[Evidence], sources: Sequence[Source]
) -> list[int]:
    """Alintisi kaynaginda bulunmayan atif numaralari (remove_citations ile silinebilir)."""
    missing = {
        c.evidence_id for c in check_evidence_quotes(evidence, sources) if c.status == "missing"
    }
    return [c.n for c in citations if c.evidence_id in missing]
