import asyncio
import socket

import httpx
import pytest

from app.tools import crawl_policy as policy
from app.tools import fetch
from app.tools.crawl_policy import CrawlPolicy, parse_robots
from app.tools.fetch import FetchError, FetchTool


@pytest.fixture
async def local_site(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(
        host: str, port: int, *, type: int
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        assert host in {"paper.example", "journal.example"}
        return [(socket.AF_INET, type, socket.IPPROTO_TCP, "", ("93.184.216.34", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    monkeypatch.setattr(policy, "_MIN_INTERVAL", 0.0)


def _response(status: int, body: bytes = b"", /, **headers: str) -> httpx.Response:
    return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))


def test_combines_agent_groups_with_wildcards_percent_encoding_and_allow_precedence() -> None:
    rules = parse_robots(
        "User-agent: *\nDisallow: /\n"
        "User-agent: MARA\nDisallow: /*.pdf$\nDisallow: /%63ollection\n"
        "User-agent: mara\nAllow: /collection/open\nAllow: /public.pdf$\nCrawl-delay: 1.5\n"
    )
    assert rules.crawl_delay == 1.5
    for path in ("/index", "/collection/open", "/public.pdf"):
        assert rules.allows(httpx.URL(f"https://paper.example{path}"))
    for path in ("/collection/closed", "/archive.pdf"):
        assert not rules.allows(httpx.URL(f"https://paper.example{path}"))


@pytest.mark.usefixtures("local_site")
async def test_redirect_requires_robots_permission_for_both_sites() -> None:
    visits: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        host, path = request.headers["host"], request.url.path
        visits.append((host, path))
        assert request.headers["user-agent"] == policy.USER_AGENT
        if path == "/robots.txt":
            if host == "journal.example":
                return _response(200, b"User-agent: *\nDisallow: /article\n")
            return _response(404)
        return _response(302, Location="https://journal.example/article")

    tool = FetchTool(transport=httpx.MockTransport(handler))
    with pytest.raises(FetchError, match=r"robots\.txt disallows"):
        await tool.run(url="https://paper.example/article")

    assert visits == [
        ("paper.example", "/robots.txt"),
        ("paper.example", "/article"),
        ("journal.example", "/robots.txt"),
    ]


@pytest.mark.usefixtures("local_site")
@pytest.mark.parametrize("status", [429, 503])
async def test_unavailable_robots_prevents_fetch(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return _response(status, **{"Retry-After": "60"})

    with pytest.raises(FetchError, match=rf"robots\.txt is unavailable.*{status}"):
        await FetchTool(transport=httpx.MockTransport(handler)).run(
            url="https://paper.example/page"
        )


@pytest.mark.usefixtures("local_site")
@pytest.mark.parametrize("status", [401, 403])
async def test_restricted_robots_does_not_determine_source_access(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path in {"/robots.txt", "/restricted"}:
            return _response(status)
        return _response(200, b"Public summary", **{"Content-Type": "text/plain"})

    tool = FetchTool(transport=httpx.MockTransport(handler))
    assert (await tool.run(url="https://paper.example/page")).text == "Public summary"
    with pytest.raises(FetchError, match=rf"HTTP {status} \(restricted source\)"):
        await tool.run(url="https://paper.example/restricted")


@pytest.mark.usefixtures("local_site")
@pytest.mark.parametrize("wait_budget_exhausted", [False, True])
async def test_crawl_delay_has_a_separate_bounded_wait(
    monkeypatch: pytest.MonkeyPatch, wait_budget_exhausted: bool
) -> None:
    visits: list[str] = []
    delays: list[float] = []
    loop = asyncio.get_running_loop()
    real_clock = loop.time
    elapsed = 0.0
    monkeypatch.setattr(loop, "time", lambda: real_clock() + elapsed)

    async def wait_turn(self: CrawlPolicy, url: httpx.URL, crawl_delay: float = 0) -> None:
        nonlocal elapsed
        delays.append(crawl_delay)
        if crawl_delay:
            elapsed += crawl_delay
            # Let the event loop process any deadline that expired during the crawl delay.
            await asyncio.sleep(0.001)

    monkeypatch.setattr(CrawlPolicy, "wait_turn", wait_turn)
    if wait_budget_exhausted:
        monkeypatch.setattr(fetch, "_CRAWL_WAIT_ALLOWANCE", 0.0)

    def handler(request: httpx.Request) -> httpx.Response:
        visits.append(request.url.path)
        if request.url.path == "/robots.txt":
            return _response(200, b"User-agent: *\nCrawl-delay: 15\n")
        return _response(200, b"%PDF-1.7\n", **{"Content-Type": "application/pdf"})

    tool = FetchTool(transport=httpx.MockTransport(handler))
    url = "https://paper.example/article.pdf"
    if wait_budget_exhausted:
        with pytest.raises(FetchError, match="deadline including crawl waits"):
            await tool.download_pdf(url=url)
        assert visits == ["/robots.txt"]
        assert delays == [0, 15]
    else:
        assert await tool.download_pdf(url=url) == (url, b"%PDF-1.7\n")
        assert await tool.download_pdf(url=url) == (url, b"%PDF-1.7\n")
        assert visits == ["/robots.txt", "/article.pdf", "/article.pdf"]
        assert delays == [0, 15, 15]


@pytest.mark.usefixtures("local_site")
async def test_caches_robots_and_retries_a_transient_response_once() -> None:
    visits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        visits.append(path)
        if path == "/robots.txt":
            return _response(404)
        if visits.count(path) == 1:
            return _response(503, **{"Retry-After": "0"})
        return _response(200, b"Public research summary", **{"Content-Type": "text/plain"})

    for _ in range(2):
        tool = FetchTool(transport=httpx.MockTransport(handler))
        await tool.run(url="https://paper.example/page")

    assert visits == ["/robots.txt", "/page", "/page", "/page"]


@pytest.mark.usefixtures("local_site")
@pytest.mark.parametrize("status", [200, 402])
async def test_reports_restricted_content(status: int) -> None:
    body = b'<script type="application/ld+json">{"isAccessibleForFree":false}</script>'

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return _response(404)
        return _response(status, body, **{"Content-Type": "text/html"})

    with pytest.raises(FetchError, match=r"requires payment|restricted source"):
        await FetchTool(transport=httpx.MockTransport(handler)).run(
            url="https://paper.example/page"
        )


async def test_concurrent_requests_share_a_host_limit_between_schemes() -> None:
    limiter = CrawlPolicy()
    clock = asyncio.get_running_loop().time
    await limiter.wait_turn(httpx.URL("https://paper.example/page"))
    start = clock()
    await asyncio.gather(
        limiter.wait_turn(httpx.URL("http://paper.example/page")),
        limiter.wait_turn(httpx.URL("https://paper.example/next")),
    )
    assert clock() - start >= 0.98
