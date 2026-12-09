"""Extract bounded, numbered text pages from public PDFs."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import groupby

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


@dataclass(frozen=True)
class _TextBlock:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    def column(self, midpoint: float) -> int:
        if self.x1 <= midpoint:
            return -1
        if self.x0 >= midpoint:
            return 1
        return 0


def _combine_lines(lines: list[_TextBlock]) -> _TextBlock:
    return _TextBlock(
        min(line.x0 for line in lines),
        min(line.y0 for line in lines),
        max(line.x1 for line in lines),
        max(line.y1 for line in lines),
        "\n".join(line.text for line in lines),
    )


def _text_blocks(page: pymupdf.Page, midpoint: float) -> Iterator[_TextBlock]:
    layout = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)  # type: ignore[no-untyped-call]
    for block in layout["blocks"]:
        lines: list[_TextBlock] = []
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if text:
                x0, y0, x1, y1 = line["bbox"]
                lines.append(_TextBlock(x0, y0, x1, y1, text))
        if not lines:
            continue

        columns = {line.column(midpoint) for line in lines}
        # MuPDF can merge adjacent lines from both columns into a single block.
        # Keep aligned header/footer fragments together as a full-width block.
        if (
            columns == {-1, 1}
            and max(line.y0 for line in lines) - min(line.y0 for line in lines) > 2
        ):
            for _, group in groupby(lines, lambda line: line.column(midpoint)):
                yield _combine_lines(list(group))
        else:
            yield _combine_lines(lines)


def _page_text(page: pymupdf.Page) -> str:
    midpoint = page.cropbox.width / 2
    text_blocks = sorted(_text_blocks(page, midpoint), key=lambda block: (block.y0, block.x0))
    ordered: list[str] = []
    has_columns = False
    # Full-width titles and sections interrupt the column flow.
    for spans_gutter, group in groupby(text_blocks, lambda block: block.column(midpoint) == 0):
        band = list(group)
        if not spans_gutter:
            left = [block for block in band if block.column(midpoint) < 0]
            right = [block for block in band if block.column(midpoint) > 0]
            if (
                left
                and right
                and left[0].y0 < max(block.y1 for block in right)
                and right[0].y0 < max(block.y1 for block in left)
            ):
                band = left + right
                has_columns = True
        ordered.extend(block.text for block in band)
    if has_columns:
        return "\n\n".join(ordered)
    # Preserve PyMuPDF's conventional text flow on pages without paired columns.
    text: str = page.get_text("text", sort=True)  # type: ignore[no-untyped-call]
    return text.strip()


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
                text = _page_text(document[index])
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


async def read_pdf(body: bytes) -> tuple[PdfPage, ...]:
    """Parse PDF bytes on the shared worker without blocking the event loop."""
    try:
        async with asyncio.timeout(_PARSE_TIMEOUT):
            return await asyncio.get_running_loop().run_in_executor(_PDF_WORKER, extract_pdf, body)
    except TimeoutError:
        raise PdfError("The PDF text extraction timed out") from None


@register_tool("pdf")
class PdfTool:
    def __init__(self, fetch: FetchTool | None = None) -> None:
        self._fetch = fetch if fetch is not None else FetchTool()

    async def run(self, *, url: str) -> PdfResult:
        final_url, body = await self._fetch.download_pdf(url=url)
        return PdfResult(final_url, await read_pdf(body))
