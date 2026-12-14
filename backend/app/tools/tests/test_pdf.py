import asyncio
import socket

import httpx
import pymupdf
import pytest

from app.tools.fetch import FetchError, FetchTool
from app.tools.pdf import PdfError, PdfPage, PdfTool, extract_pdf


async def test_pdf_uses_safe_download_and_preserves_page_numbers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pymupdf.open() as document:  # type: ignore[no-untyped-call]
        document.new_page()
        document.new_page().insert_text((60, 80), "EdgeFace reached 99.73 percent on LFW.")
        body = document.tobytes()

    async def resolve(host: str, port: int, *, type: int) -> list[tuple[object, ...]]:
        assert (host, port) == ("paper.example", 443)
        return [(socket.AF_INET, type, socket.IPPROTO_TCP, "", ("93.184.216.34", port))]

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "paper.example"
        assert request.extensions["sni_hostname"] == "paper.example"
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"Content-Type": "application/octet-stream"},
            stream=httpx.ByteStream(body),
        )

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    transport = httpx.MockTransport(respond)
    url = "https://paper.example/document"
    result = await PdfTool(FetchTool(transport=transport)).run(url=url)
    assert result.url == url
    assert result.pages == (PdfPage(2, "EdgeFace reached 99.73 percent on LFW."),)

    too_small = FetchTool(transport=transport, max_bytes=4)
    with pytest.raises(FetchError, match="size limit"):
        await PdfTool(too_small).run(url=url)


def test_pdf_reads_each_column_before_moving_to_the_next() -> None:
    heading = "Evaluation of mobile face recognition in a two-column paper"
    left_start = "The mobile models"
    left_end = "exceed 99.70 percent on LFW."
    left_second = "This comparison closes the left column."
    right_start = "3.1 EdgeFace Architecture"
    right_second = "This discussion closes the right column."
    with pymupdf.open() as document:  # type: ignore[no-untyped-call]
        document.new_page().insert_text((50, 72), "Ordinary single-column page.")
        document.new_page()
        page = document.new_page(width=612, height=792)
        page.insert_text((50, 52), heading, fontsize=13)
        # Deliberately alternate columns in the content stream. The right heading
        # also overlaps the first left paragraph vertically.
        page.insert_text((320, 96), right_start)
        page.insert_text((50, 93), f"{left_start}\n{left_end}")
        page.insert_text((320, 160), right_second)
        page.insert_text((50, 180), left_second)
        pages = extract_pdf(document.tobytes())

    assert pages[0] == PdfPage(1, "Ordinary single-column page.")
    assert pages[1] == PdfPage(
        3,
        "\n\n".join([heading, f"{left_start}\n{left_end}", left_second, right_start, right_second]),
    )


@pytest.mark.parametrize("body", [b"<html>not a PDF</html>", b"%PDF-1.7\nbroken"])
def test_pdf_rejects_non_pdf_or_malformed_bytes(body: bytes) -> None:
    with pytest.raises(PdfError, match="PDF"):
        extract_pdf(body)
