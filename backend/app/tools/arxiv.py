"""Search the arXiv Atom API and normalize records for the Searcher."""

import asyncio
import re
from datetime import datetime
from weakref import WeakKeyDictionary
from xml.etree import ElementTree

from .academic import AcademicResult, request_metadata, validate_search
from .base import ToolError, register_tool

ARXIV_URL = "https://export.arxiv.org/api/query"
_NAMESPACES = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
_ARXIV_ID = re.compile(r"(?:\d{4}\.\d{4,5}|[a-z][a-z.-]*/\d{7})(?:v\d+)?")
_REQUEST_INTERVAL = 3.0


class _RequestGate:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.next_request = 0.0


_GATES: WeakKeyDictionary[asyncio.AbstractEventLoop, _RequestGate] = WeakKeyDictionary()


def _text(entry: ElementTree.Element, path: str) -> str:
    return " ".join((entry.findtext(path, default="", namespaces=_NAMESPACES) or "").split())


def _parse_feed(payload: bytes, max_results: int) -> list[AcademicResult]:
    # The Atom interface never needs DTDs or entity declarations.
    if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
        raise ToolError("arXiv returned XML declarations outside the Atom format")
    try:
        # Accept UTF-8 only so the declaration check covers all bytes parsed below.
        root = ElementTree.fromstring(payload.decode("utf-8-sig"))  # noqa: S314
    except (UnicodeError, ElementTree.ParseError):
        raise ToolError("arXiv returned an invalid Atom response") from None
    if root.tag != f"{{{_NAMESPACES['atom']}}}feed":
        raise ToolError("arXiv returned an invalid Atom response")
    results: list[AcademicResult] = []
    for entry in root.findall("atom:entry", _NAMESPACES)[:max_results]:
        identifier = _text(entry, "atom:id").partition("/abs/")[2]
        title = _text(entry, "atom:title")
        if not _ARXIV_ID.fullmatch(identifier) or not title:
            raise ToolError("arXiv returned an invalid article record")
        published = _text(entry, "atom:published")
        try:
            year = datetime.fromisoformat(published).year if published else None
        except ValueError:
            raise ToolError("arXiv returned an invalid publication date") from None
        authors = tuple(
            name
            for author in entry.findall("atom:author", _NAMESPACES)
            if (name := _text(author, "atom:name"))
        )
        results.append(
            AcademicResult(
                url=f"https://arxiv.org/abs/{identifier}",
                pdf_url=f"https://arxiv.org/pdf/{identifier}",
                title=title,
                snippet=_text(entry, "atom:summary"),
                doi=_text(entry, "arxiv:doi") or None,
                authors=authors,
                year=year,
                score=1.0 / (len(results) + 1),
            )
        )
    return results


@register_tool("arxiv")
class ArxivTool:
    async def run(self, *, query: str, max_results: int = 5) -> list[AcademicResult]:
        query = validate_search(query, max_results)
        terms = re.findall(r"[^\W_]+", query)[:12]
        if not terms:
            raise ValueError("arXiv query must contain a search term")
        loop = asyncio.get_running_loop()
        gate = _GATES.setdefault(loop, _RequestGate())
        async with gate.lock:
            delay = gate.next_request - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            gate.next_request = loop.time() + _REQUEST_INTERVAL
            payload = await request_metadata(
                "arXiv",
                ARXIV_URL,
                {
                    "search_query": " AND ".join(f"all:{term}" for term in terms),
                    "start": 0,
                    "max_results": max_results,
                    "sortBy": "relevance",
                },
                {"Accept": "application/atom+xml", "User-Agent": "MARA-Research-Assistant/0.1"},
            )
        return _parse_feed(payload, max_results)
