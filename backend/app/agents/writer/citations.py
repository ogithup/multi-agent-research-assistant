"""Citation helpers: [n] <-> source mapping, bibliography, link format validation."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

from app.orchestrator.contracts import Source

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
