"""Extract bounded, numbered text pages from public PDFs."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pymupdf

from .base import ToolError, register_tool
from .fetch import FetchTool

_MAX_PAGES = 150
_MAX_CHARS = 250_000
_PARSE_TIMEOUT = 10.0
# Keep every PyMuPDF call on the same worker since the library is not thread-safe.
_PDF_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-reader")


class PdfError(ToolError):
    """The PDF could not be read within the tool's limits."""


@dataclass(frozen=True)
class PdfPage:
    number: int
    text: str


@dataclass(frozen=True)
class PdfResult:
    url: str
    pages: tuple[PdfPage, ...]


def extract_pdf(body: bytes) -> tuple[PdfPage, ...]:
    if b"%PDF-" not in body[:1024]:
        raise PdfError("The response has no PDF header")
    pages: list[PdfPage] = []
    chars = 0
    try:
        with pymupdf.open(stream=body, filetype="pdf") as document:  # type: ignore[no-untyped-call]
            if not document.is_pdf or document.needs_pass:
                raise PdfError("Expected a readable PDF without password protection")
            if document.page_count > _MAX_PAGES:
                raise PdfError("The PDF exceeds the page limit")
            for index in range(document.page_count):
                text = document.get_page_text(index, sort=True).strip()
                chars += len(text)
                if chars > _MAX_CHARS:
                    raise PdfError("The PDF exceeds the extracted text limit")
                if text:
                    pages.append(PdfPage(index + 1, text))
    except PdfError:
        raise
    except (pymupdf.FileDataError, ValueError, RuntimeError):
        raise PdfError("The PDF data could not be parsed") from None
    if not pages:
        raise PdfError("The PDF has no readable text")
    return tuple(pages)


@register_tool("pdf")
class PdfTool:
    def __init__(self, fetch: FetchTool | None = None) -> None:
        self._fetch = fetch if fetch is not None else FetchTool()

    async def run(self, *, url: str) -> PdfResult:
        final_url, body = await self._fetch.download_pdf(url=url)
        try:
            async with asyncio.timeout(_PARSE_TIMEOUT):
                pages = await asyncio.get_running_loop().run_in_executor(
                    _PDF_WORKER, extract_pdf, body
                )
        except TimeoutError:
            raise PdfError("The PDF text extraction timed out") from None
        return PdfResult(final_url, pages)
