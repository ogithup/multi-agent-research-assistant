"""Output hygiene for the Writer (S4-MA-2): language choice and prompt-injection defences.

Text that came from the web reaches the report through the Analyst's findings, and the
LLM-written sections (summary, limitations) read those findings. Prompt rules alone are
not enough, so code also removes what an injected page could use to attack the reader:
images and links (data exfiltration), raw HTML, extra headings that break the template,
and bare URLs in model-written text.
"""

from __future__ import annotations

import re

SUPPORTED_LANGS = ("tr", "en")

_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)\s]*)[^)]*\)")
_HTML = re.compile(r"</?[A-Za-z][^>]*>|<!--.*?-->", re.S)
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
_SPACES = re.compile(r"[ \t]{2,}")


def normalize_lang(lang: str | None) -> str:
    """Only ``tr`` and ``en`` have titles and prompts; anything else falls back to ``tr``."""
    code = (lang or "").strip().lower().split("-")[0]
    return code if code in SUPPORTED_LANGS else "tr"


def clean_finding(text: str) -> str:
    """A finding is data from the web: drop images, link targets and HTML, keep the words."""
    text = _IMAGE.sub("", text)
    text = _LINK.sub(r"\1", text)
    text = _HTML.sub("", text)
    return _SPACES.sub(" ", text).strip()


def clean_model_text(text: str) -> str:
    """LLM-written section: no images, links, HTML, URLs or headings of its own."""
    text = clean_finding(text)
    text = _URL.sub("", text)
    text = _HEADING.sub("", text)
    return _SPACES.sub(" ", text).strip()


def as_bullets(text: str) -> str:
    """Every non-empty line becomes a ``- `` bullet (the limitations section is a list)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(ln if ln.startswith(("- ", "* ")) else f"- {ln}" for ln in lines)


LIMITS_FALLBACK = {
    "tr": {
        "unknowns": "Cevaplanamayan nokta sayısı: {n}.",
        "contradictions": "Kaynaklar arasında tespit edilen çelişki sayısı: {n}.",
        "unreachable": "Erişilemeyen kaynak sayısı: {n}.",
        "sources": "Rapor {n} kaynağa atıf yapıyor; sonuçlar bu kaynaklarla sınırlıdır.",
    },
    "en": {
        "unknowns": "Number of open questions: {n}.",
        "contradictions": "Contradictions found between sources: {n}.",
        "unreachable": "Sources that could not be reached: {n}.",
        "sources": "The report cites {n} sources; its conclusions are limited to them.",
    },
}


def limits_fallback(
    lang: str, *, unknowns: int, contradictions: int, unreachable: int, sources: int
) -> str:
    """Readable limitations built by code when the model call fails."""
    t = LIMITS_FALLBACK[normalize_lang(lang)]
    return "\n".join(
        [
            f"- {t['unknowns'].format(n=unknowns)}",
            f"- {t['contradictions'].format(n=contradictions)}",
            f"- {t['unreachable'].format(n=unreachable)}",
            f"- {t['sources'].format(n=sources)}",
        ]
    )
