from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse


CITATION_PATTERN = re.compile(r"\[(\d+)\]")


@dataclass(frozen=True)
class CitationEntry:
    index: int
    source_id: str
    title: str
    url: str


def extract_citation_indices(markdown_text: str) -> list[int]:
    """Metin icinde gecen [n] bicimindeki benzersiz atif numaralarini sira bozulmadan dondurur."""
    seen: set[int] = set()
    ordered: list[int] = []
    for match in CITATION_PATTERN.finditer(markdown_text):
        num = int(match.group(1))
        if num not in seen:
            seen.add(num)
            ordered.append(num)
    return ordered


def is_valid_source_link(link: str | None) -> bool:
    """Kaynak URL veya DOI baglantisinin gecerli formatta olup olmadigini dogrular (NFR-08)."""
    if not link or not isinstance(link, str):
        return False

    cleaned = link.strip()
    if not cleaned:
        return False

    if cleaned.startswith("10.") and "/" in cleaned:
        return True

    parsed = urlparse(cleaned)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def map_citations_to_sources(
    markdown_text: str,
    sources: list[dict[str, Any]],
) -> tuple[list[CitationEntry], list[int]]:
    """
    Metindeki [n] atiflarini 1-tabanli kaynak listesiyle esler.
    Donus: (eslesen_atiflar, gecersiz_veya_eksik_atif_numaralari)
    """
    used_indices = extract_citation_indices(markdown_text)
    matched: list[CitationEntry] = []
    invalid_indices: list[int] = []

    for idx in used_indices:
        if 1 <= idx <= len(sources):
            src = sources[idx - 1]
            url = str(src.get("url") or src.get("doi") or "").strip()
            if is_valid_source_link(url):
                matched.append(
                    CitationEntry(
                        index=idx,
                        source_id=str(src.get("id") or f"s_{idx}"),
                        title=str(src.get("title") or f"Kaynak {idx}"),
                        url=url,
                    )
                )
            else:
                invalid_indices.append(idx)
        else:
            invalid_indices.append(idx)

    return matched, invalid_indices


def build_bibliography(entries: list[CitationEntry]) -> str:
    """Dogrulanmis atif eslesmelerinden Markdown kaynakca bolumu uretir."""
    if not entries:
        return "## Kaynakça\n- Doğrulanmış kaynak bulunamadı."

    lines = ["## Kaynakça"]
    for entry in entries:
        lines.append(f"- [{entry.index}] {entry.title} — {entry.url}")
    return "\n".join(lines)
