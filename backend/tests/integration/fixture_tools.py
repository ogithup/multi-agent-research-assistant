"""Rumeysa'nın ortak kaynak fixture'ı (tests/fixtures/sources) ile çalışan araçlar.

Gerçek `ToolRegistry`'ye kaydedilir; ajanlar araçları üretimdeki gibi `ctx.tools.get(...)`
ile bulur. Ağ yok, anahtar yok.

* web_search  sorguyla kelime örtüşmesine göre sıralar (alt sorulara farklı sonuçlar düşer)
* fetch       fixture'daki metni ve konumunu (`location`) döner; metni yoksa ToolError
* pdf         `.pdf` kaynaklar için tek sayfalık PdfResult; metni yoksa ToolError
              (arXiv /abs/ sayfalarında Reader PDF'i dener, olmazsa fetch'e düşer)
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.tools import ToolError, ToolRegistry
from app.tools.pdf import PdfPage, PdfResult

FIXTURE = Path(__file__).parents[1] / "fixtures" / "sources" / "edgeface_ghostfacenets.json"
_WORD = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")


def load_scenario(path: Path = FIXTURE) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2}


class FixtureWebSearch:
    def __init__(self, scenario: dict[str, Any]) -> None:
        self.results: list[dict[str, Any]] = scenario["search_results"]
        self.queries: list[str] = []

    async def run(self, *, query: str, max_results: int = 5, **_: Any) -> list[dict[str, Any]]:
        self.queries.append(query)
        terms = _words(query)
        scored = sorted(
            enumerate(self.results),
            key=lambda item: (
                -len(terms & _words(f"{item[1]['title']} {item[1]['snippet']}")),
                item[0],
            ),
        )
        return [dict(result) for _, result in scored[:max_results]]


class _Documents:
    def __init__(self, scenario: dict[str, Any], blocked: set[str]) -> None:
        self.by_url = {d["url"]: d for d in scenario["documents"]}
        self.blocked = blocked
        self.urls: list[str] = []

    def get(self, url: str) -> dict[str, Any]:
        self.urls.append(url)
        if url in self.blocked or url not in self.by_url:
            raise ToolError(f"fixture'da metin yok: {url}")
        return self.by_url[url]


class FixtureFetch:
    def __init__(self, docs: _Documents) -> None:
        self.docs = docs

    async def run(self, *, url: str, **_: Any) -> dict[str, Any]:
        doc = self.docs.get(url)
        return {"url": url, "text": doc["text"], "location": doc.get("location", "")}


class FixturePdf:
    def __init__(self, docs: _Documents) -> None:
        self.docs = docs

    async def run(self, *, url: str, **_: Any) -> PdfResult:
        doc = self.docs.get(url)
        return PdfResult(url=url, pages=(PdfPage(number=1, text=doc["text"]),))


class FixtureTools:
    """fixture_registry() dönüşü: kayıt defteri + gözlem için araç örnekleri."""

    def __init__(self, scenario: dict[str, Any], blocked: set[str]) -> None:
        self.docs = _Documents(scenario, blocked)
        self.search = FixtureWebSearch(scenario)
        self.fetch = FixtureFetch(self.docs)
        self.pdf = FixturePdf(self.docs)
        self.registry = ToolRegistry()
        self.registry.register("web_search")(lambda: self.search)
        self.registry.register("fetch")(lambda: self.fetch)
        self.registry.register("pdf")(lambda: self.pdf)

    @property
    def read_urls(self) -> list[str]:
        return self.docs.urls


def fixture_registry(
    scenario: dict[str, Any] | None = None, *, blocked: set[str] | None = None
) -> FixtureTools:
    return FixtureTools(scenario or load_scenario(), blocked or set())
