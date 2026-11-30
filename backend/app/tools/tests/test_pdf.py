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


@pytest.mark.parametrize("body", [b"<html>not a PDF</html>", b"%PDF-1.7\nbroken"])
def test_pdf_rejects_non_pdf_or_malformed_bytes(body: bytes) -> None:
    with pytest.raises(PdfError, match="PDF"):
        extract_pdf(body)
