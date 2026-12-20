"""Report export as Markdown or PDF (FR-13, S4-MU-2).

* Markdown: the report as the writer produced it, under a short header (question, date)
  and with the bibliography appended if the body lacks one.
* PDF: the same Markdown → HTML (markdown-it, raw HTML disabled) → PyMuPDF Story, A4.
  PyMuPDF ships fonts that cover Turkish (and CJK/Arabic fallbacks), so no system fonts.
* Every export is also written to object storage (``exports`` bucket) under
  ``<user>/<report>/<version>.<ext>``; later downloads are served from there. Storage
  problems never fail a download: the file is rendered again.
"""

from __future__ import annotations

import asyncio
import html
import io
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pymupdf
import structlog
from markdown_it import MarkdownIt

from app.schemas.report import ExportFormat, ReportRead
from app.services.storage import ObjectStorage

logger = structlog.get_logger(__name__)

# Bump when the rendering changes so stored files are regenerated.
EXPORT_VERSION = "v1"
CONTENT_TYPES: dict[str, str] = {
    "md": "text/markdown; charset=utf-8",
    "pdf": "application/pdf",
}
_BIBLIOGRAPHY = re.compile(r"^#{1,3}\s*(kaynakça|kaynaklar|references|sources)\b", re.I | re.M)

PDF_CSS = """
body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.4; color: #1a1a1a; }
h1 { font-size: 18pt; margin: 0 0 6pt 0; }
h2 { font-size: 14pt; margin: 14pt 0 4pt 0; }
h3 { font-size: 12pt; margin: 10pt 0 3pt 0; }
p, li { margin: 0 0 5pt 0; }
table { border-collapse: collapse; margin: 6pt 0; width: 100%; }
th, td { border: 0.5pt solid #999; padding: 3pt 5pt; font-size: 9.5pt; }
th { background-color: #eeeeee; }
code { font-family: monospace; font-size: 9pt; }
pre { font-family: monospace; font-size: 9pt; background-color: #f5f5f5; padding: 5pt; }
a { color: #1a56b0; text-decoration: none; }
.meta { color: #666666; font-size: 9pt; margin-bottom: 10pt; }
blockquote { margin: 0 0 10pt 0; padding-left: 8pt; border-left: 2pt solid #cccccc; color: #444444; }
"""

# breaks=True: the writer puts bibliography entries on single lines; keep them apart.
# PyMuPDF has no type hints; keep the untyped calls in one place.
_pm: Any = pymupdf

_md = MarkdownIt("commonmark", {"html": False, "linkify": False, "breaks": True}).enable("table")


@dataclass(slots=True)
class ExportFile:
    content: bytes
    content_type: str
    filename: str


def _slug(text: str, limit: int = 60) -> str:
    table = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    slug = re.sub(r"[^a-z0-9]+", "-", text.translate(table).lower()).strip("-")
    return slug[:limit].rstrip("-") or "rapor"


def filename_for(report: ReportRead, fmt: ExportFormat) -> str:
    return f"mara-{_slug(report.title or report.question)}.{fmt}"


def to_markdown(report: ReportRead, *, now: datetime | None = None) -> str:
    created = report.created_at or now or datetime.now(UTC)
    body = report.markdown.strip()
    header = [f"> **Soru:** {report.question}", ">", f"> **Tarih:** {created:%d.%m.%Y %H:%M} UTC"]
    if report.partial:
        header += [">", "> **Not:** Bütçe ya da süre sınırı nedeniyle rapor kısmi."]
    parts = [*header, "", body]
    if report.sources and not _BIBLIOGRAPHY.search(body):
        parts += ["", "## Kaynakça", ""]
        parts += [f"[{s.n}] {s.title} — {s.url}" for s in sorted(report.sources, key=lambda s: s.n)]
    if report.inaccessible_sources and "erişilemeyen" not in body.lower():
        parts += ["", "## Erişilemeyen kaynaklar", ""]
        parts += [f"- {url}" for url in report.inaccessible_sources]
    return "\n".join(parts).rstrip() + "\n"


def _render_pdf(markdown: str, title: str) -> bytes:
    body = _md.render(markdown)
    page = (
        f"<h1>{html.escape(title)}</h1>"
        f'<p class="meta">MARA — Multi-Agent Research Assistant</p>{body}'
    )
    story = _pm.Story(html=page, user_css=PDF_CSS)
    buffer = io.BytesIO()
    writer = _pm.DocumentWriter(buffer)
    mediabox = _pm.paper_rect("a4")
    where = _pm.Rect(50, 50, mediabox.width - 50, mediabox.height - 55)
    more = True
    while more:
        device = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
    writer.close()
    # Page numbers + document metadata in a second pass.
    doc = _pm.open(stream=buffer.getvalue(), filetype="pdf")
    for i, pdf_page in enumerate(doc, 1):
        pdf_page.insert_text(
            (mediabox.width / 2 - 12, mediabox.height - 28),
            f"{i} / {doc.page_count}",
            fontsize=8,
            color=(0.4, 0.4, 0.4),
        )
    doc.set_metadata({"title": title, "creator": "MARA", "producer": "MARA export"})
    data: bytes = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


async def render(report: ReportRead, fmt: ExportFormat) -> bytes:
    markdown = to_markdown(report)
    if fmt == "md":
        return markdown.encode("utf-8")
    title = report.title or report.question
    # PDF layout is CPU work: keep the event loop free.
    return await asyncio.to_thread(_render_pdf, markdown, title)


def storage_key(user_id: uuid.UUID, report_id: uuid.UUID, fmt: ExportFormat) -> str:
    return f"{user_id}/{report_id}/{EXPORT_VERSION}.{fmt}"


async def export_report(
    report: ReportRead, user_id: uuid.UUID, fmt: ExportFormat, storage: ObjectStorage | None
) -> ExportFile:
    key = storage_key(user_id, report.id, fmt)
    content: bytes | None = None
    if storage is not None:
        try:
            content = await storage.get(key)
        except Exception:  # not stored yet, or storage down
            content = None
    if content is None:
        content = await render(report, fmt)
        if storage is not None:
            try:
                await storage.put(key, content, CONTENT_TYPES[fmt].split(";")[0])
            except Exception as exc:  # the user still gets the file
                logger.warning("export_store_failed", key=key, error=type(exc).__name__)
    return ExportFile(content, CONTENT_TYPES[fmt], filename_for(report, fmt))


async def delete_exports(storage: ObjectStorage, user_id: uuid.UUID, report_id: uuid.UUID) -> None:
    """Remove stored exports of a report (soft delete, DELETE /me)."""
    formats: tuple[ExportFormat, ...] = ("md", "pdf")
    for fmt in formats:
        try:
            await storage.delete(storage_key(user_id, report_id, fmt))
        except Exception as exc:
            logger.warning(
                "export_delete_failed", report_id=str(report_id), error=type(exc).__name__
            )
