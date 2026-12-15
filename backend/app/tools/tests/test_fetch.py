import asyncio
import gzip
import socket
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx
import pytest

from app.tools import crawl_policy as policy
from app.tools.fetch import FetchError, FetchTool

_HOST = "paper.example"
_PAGE = f"https://{_HOST}/article"
_PUBLIC_IP = "93.184.216.34"


@pytest.fixture
async def fake_dns(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    monkeypatch.setattr(policy, "_MIN_INTERVAL", 0.0)
    records = {_HOST: [_PUBLIC_IP]}

    async def getaddrinfo(
        host: str, port: int, *, type: int
    ) -> list[tuple[int, int, int, str, tuple[str, int] | tuple[str, int, int, int]]]:
        return [
            (socket.AF_INET6, type, socket.IPPROTO_TCP, "", (address, port, 0, 0))
            if ":" in address
            else (socket.AF_INET, type, socket.IPPROTO_TCP, "", (address, port))
            for address in records.get(host, [host])
        ]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    return records


def _forbidden_request(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"An outbound request was made to {request.url}")


def _mock_site(
    handler: Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]],
) -> httpx.MockTransport:
    async def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        result = handler(request)
        return result if isinstance(result, httpx.Response) else await result

    return httpx.MockTransport(respond)


def _text_response(body: bytes, **headers: str) -> httpx.Response:
    return httpx.Response(
        200, headers={"Content-Type": "text/plain", **headers}, stream=httpx.ByteStream(body)
    )


async def test_fetch_pins_address_and_extracts_html(fake_dns: dict[str, list[str]]) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL(f"https://{_PUBLIC_IP}/article")
        assert request.headers["host"] == _HOST
        assert request.extensions["sni_hostname"] == _HOST
        assert request.headers["accept-encoding"] == "gzip, identity"
        text = (
            "Edge devices use smaller models to limit their memory footprint. "
            "This paper evaluates model sizes on mobile hardware and compares the results."
        )
        html = (
            "<html><head><title>Mobile models</title></head><body>"
            f"<article><p>{text}</p></article><script>unwantedScript()</script></body></html>"
        )
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            stream=httpx.ByteStream(html.encode("utf-8")),
        )

    result = await FetchTool(transport=_mock_site(handler)).run(url=_PAGE)
    assert result.url == _PAGE
    assert result.content_type == "text/html"
    assert "Edge devices use smaller models" in result.text
    assert "unwantedScript" not in result.text


async def test_fetch_accepts_public_ipv6(fake_dns: dict[str, list[str]]) -> None:
    address = "2606:4700::1111"
    fake_dns[_HOST] = [address]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL(f"https://[{address}]/article")
        assert request.headers["host"] == _HOST
        return _text_response(b"Verification benchmark")

    result = await FetchTool(transport=_mock_site(handler)).run(url=_PAGE)
    assert result.text == "Verification benchmark"


@pytest.mark.parametrize("failure", [httpx.ConnectError, httpx.ConnectTimeout])
async def test_fetch_falls_back_to_verified_ipv4(
    fake_dns: dict[str, list[str]], failure: type[httpx.RequestError]
) -> None:
    ipv6 = "2606:4700::1111"
    fake_dns[_HOST] = [ipv6, ipv6, _PUBLIC_IP]
    attempts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request.url.host)
        assert request.headers["host"] == _HOST
        assert request.extensions["sni_hostname"] == _HOST
        if request.url.host == ipv6:
            raise failure("Connection unavailable")
        return _text_response(b"Verification benchmark")

    result = await FetchTool(transport=_mock_site(handler)).run(url=_PAGE)
    assert result.text == "Verification benchmark"
    assert attempts == [ipv6, _PUBLIC_IP]


async def test_fetch_reads_chunked_gzip_members(fake_dns: dict[str, list[str]]) -> None:
    body = gzip.compress(b"Research ") + gzip.compress(b"benchmark")

    class Chunks(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for offset in range(0, len(body), 7):
                yield body[offset : offset + 7]

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"Content-Type": "text/plain", "Content-Encoding": "gzip"}, stream=Chunks()
        )

    result = await FetchTool(transport=_mock_site(handler)).run(url=_PAGE)
    assert result.text == "Research benchmark"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (gzip.compress(b"a" * 800), "decompressed response exceeds"),
        (gzip.compress(b"Research")[:-2], "gzip response ended"),
        (b"Invalid gzip", "invalid gzip"),
    ],
)
async def test_fetch_rejects_invalid_or_oversize_gzip(
    fake_dns: dict[str, list[str]], body: bytes, message: str
) -> None:
    assert len(body) < 100
    transport = _mock_site(lambda _: _text_response(body, **{"Content-Encoding": "gzip"}))
    with pytest.raises(FetchError, match=message):
        await FetchTool(max_bytes=100, transport=transport).run(url=_PAGE)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("file:///tmp/article", "HTTP"),
        (f"https://user@{_HOST}/article", "credentials"),
        (f"https://{_HOST}:8443/article", "standard"),
        ("http://127.0.0.1", "public"),
        ("http://[::1]", "public"),
    ],
)
async def test_fetch_rejects_unsupported_destinations(
    fake_dns: dict[str, list[str]], url: str, message: str
) -> None:
    tool = FetchTool(transport=httpx.MockTransport(_forbidden_request))
    with pytest.raises(FetchError, match=message):
        await tool.run(url=url)


async def test_fetch_rejects_dns_if_any_answer_is_private(fake_dns: dict[str, list[str]]) -> None:
    fake_dns[_HOST].append("10.0.0.1")
    tool = FetchTool(transport=httpx.MockTransport(_forbidden_request))
    with pytest.raises(FetchError, match="public"):
        await tool.run(url=_PAGE)


async def test_fetch_pins_each_redirect_target(fake_dns: dict[str, list[str]]) -> None:
    final_host = "journal.example"
    final_ip = "93.184.216.35"
    fake_dns[final_host] = [final_ip]
    requested_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_hosts.append(request.headers["host"])
        if request.url.host == _PUBLIC_IP:
            return httpx.Response(302, headers={"Location": f"https://{final_host}/saved"})
        assert request.url.host == final_ip
        assert request.headers["host"] == final_host
        assert request.extensions["sni_hostname"] == final_host
        return _text_response(b"Verification benchmark")

    result = await FetchTool(transport=_mock_site(handler)).run(url=_PAGE)
    assert requested_hosts == [_HOST, final_host]
    assert result.url == f"https://{final_host}/saved"


async def test_fetch_blocks_redirect_to_private_address(fake_dns: dict[str, list[str]]) -> None:
    blocked_host = "unavailable.example"
    fake_dns[blocked_host] = ["10.0.0.1"]
    requested_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_hosts.append(request.headers["host"])
        return httpx.Response(302, headers={"Location": f"https://{blocked_host}/article"})

    tool = FetchTool(transport=_mock_site(handler))
    with pytest.raises(FetchError, match="public"):
        await tool.run(url=_PAGE)
    assert requested_hosts == [_HOST]


async def test_fetch_limits_redirects(fake_dns: dict[str, list[str]]) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"Location": "/article"})

    tool = FetchTool(transport=_mock_site(handler))
    with pytest.raises(FetchError, match="redirect limit"):
        await tool.run(url=_PAGE)
    assert len(requests) == 4


@pytest.mark.parametrize(
    ("response_factory", "message"),
    [
        (lambda: _text_response(b"1234", **{"Content-Length": "100"}), "size limit"),
        (lambda: _text_response(b"12345"), "size limit"),
        (lambda: _text_response(b"1234", **{"Content-Encoding": "br"}), "unsupported content"),
        (lambda: httpx.Response(200, headers={"Content-Type": "application/pdf"}), "not HTML"),
        (lambda: httpx.Response(404), "HTTP 404"),
    ],
)
async def test_fetch_rejects_bad_responses(
    fake_dns: dict[str, list[str]],
    response_factory: Callable[[], httpx.Response],
    message: str,
) -> None:
    tool = FetchTool(max_bytes=4, transport=_mock_site(lambda _: response_factory()))
    with pytest.raises(FetchError, match=message):
        await tool.run(url=_PAGE)


async def test_fetch_deadline_cancels_stream(fake_dns: dict[str, list[str]]) -> None:
    stream_closed = False

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"Partial text"
            await asyncio.Event().wait()

        async def aclose(self) -> None:
            nonlocal stream_closed
            stream_closed = True

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, stream=SlowBody())

    tool = FetchTool(timeout_seconds=0.1, transport=_mock_site(handler))
    with pytest.raises(FetchError, match="deadline"):
        await tool.run(url=_PAGE)
    assert stream_closed
