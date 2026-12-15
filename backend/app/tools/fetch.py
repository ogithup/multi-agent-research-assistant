"""Download bounded public web pages and extract their main text."""

from __future__ import annotations

import asyncio
import math
import re
import socket
import zlib
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import partial
from html.parser import HTMLParser
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address

import httpx
from trafilatura import extract

from .base import ToolError, register_tool
from .crawl_policy import USER_AGENT, RobotsRules, crawl_policy, parse_robots

_DEFAULT_PORTS = {"http": 80, "https": 443}
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 3
_ROBOTS_REDIRECTS = 5
_ROBOTS_MAX_BYTES = 512 * 1024
_CONNECT_TIMEOUT = 3.0
_CRAWL_WAIT_ALLOWANCE = 45.0
_RETRY_STATUSES = {429, 502, 503, 504}
_RESTRICTED_STATUSES = {401, 402, 403, 451}
_MAX_RETRY_DELAY = 3.0
_HTML_TYPES = {"text/html", "application/xhtml+xml"}
_PDF_TYPES = {"application/pdf", "application/octet-stream"}
_PUBLIC_IPV6_SPACE = IPv6Network("2000::/3")
_PAID_CONTENT = re.compile(r'"isAccessibleForFree"\s*:\s*(?:false\b|"false")', re.I)


class FetchError(ToolError):
    """The requested page could not be fetched or read safely."""


class BinaryContentError(FetchError):
    """The response may be a PDF and needs the PDF reader."""


@dataclass(frozen=True)
class FetchResult:
    url: str
    text: str
    content_type: str


def _validate_url(url: str | httpx.URL) -> httpx.URL:
    target = httpx.URL(url)
    if target.scheme not in _DEFAULT_PORTS or not target.host or target.userinfo:
        raise FetchError("Expected an absolute HTTP(S) URL without credentials")
    if target.port is not None:  # HTTPX normalizes explicit default ports to None.
        raise FetchError("Only standard HTTP(S) ports are allowed")
    return target.copy_with(fragment=None)


def _public_address(raw: str) -> IPv4Address | IPv6Address:
    address = ip_address(raw)
    if isinstance(address, IPv6Address):
        if address.scope_id is not None:
            raise FetchError("Only public server addresses are allowed")
        if address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        elif (
            address not in _PUBLIC_IPV6_SPACE
            or address.sixtofour is not None
            or address.teredo is not None
        ):
            raise FetchError("Only public server addresses are allowed")
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise FetchError("Only public server addresses are allowed")
    return address


async def _resolve_public_addresses(host: str, port: int) -> list[IPv4Address | IPv6Address]:
    records = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(_public_address(str(sockaddr[0])) for *_, sockaddr in records))
    if not addresses:
        raise FetchError("The hostname has no usable address")
    return addresses


async def _read_body(response: httpx.Response, max_bytes: int) -> bytearray:
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if encoding not in {"identity", "gzip"}:
        raise FetchError("The response uses an unsupported content encoding")
    length = response.headers.get("Content-Length")
    if length is not None:
        if not length.isascii() or not length.isdecimal():
            raise FetchError("The response has an invalid Content-Length")
        try:
            declared_size = int(length)
        except ValueError:
            raise FetchError("The response has an invalid Content-Length") from None
        if declared_size > max_bytes:
            raise FetchError("The response exceeds the download size limit")

    body = bytearray()
    received = 0
    decoder = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    async for chunk in response.aiter_raw():
        received += len(chunk)
        if received > max_bytes:
            raise FetchError("The response exceeds the download size limit")
        if decoder is None:
            body.extend(chunk)
            continue
        while chunk:
            if decoder.eof:
                decoder = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
            remaining = max_bytes - len(body)
            try:
                decoded = decoder.decompress(chunk, remaining + 1)
            except zlib.error:
                raise FetchError("The response contains invalid gzip data") from None
            if len(decoded) > remaining:
                raise FetchError("The decompressed response exceeds the size limit")
            body.extend(decoded)
            chunk = decoder.unused_data
    if decoder is not None and not decoder.eof:
        raise FetchError("The gzip response ended before the stream was complete")
    return body


def _decode_text(body: bytearray, encoding: str) -> str:
    # Hand the extractor Unicode so it cannot decompress the input a second time.
    try:
        return body.decode(encoding, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _content_type(response: httpx.Response) -> str:
    value: str = response.headers.get("Content-Type", "")
    return value.split(";", 1)[0].strip().lower()


class _AccessMetadata(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._structured_data = False
        self.restricted = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self._structured_data = dict(attrs).get("type") == "application/ld+json"

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._structured_data = False

    def handle_data(self, data: str) -> None:
        if self._structured_data and _PAID_CONTENT.search(data):
            self.restricted = True


def _extract_html(text: str, url: str) -> str:
    metadata = _AccessMetadata()
    metadata.feed(text)
    if metadata.restricted:
        raise FetchError("The source signals that access requires payment")
    return extract(text, url=url, include_comments=False) or ""


def _retry_delay(response: httpx.Response) -> float:
    value: str = response.headers.get("Retry-After", "").strip()
    if not value:
        return 0.5
    try:
        if value.isascii() and value.isdecimal():
            return float(value)
        date = parsedate_to_datetime(value)
        return max(
            0.0,
            (
                (date if date.tzinfo else date.replace(tzinfo=UTC)) - datetime.now(UTC)
            ).total_seconds(),
        )
    except (ValueError, TypeError, OverflowError):
        return math.inf


@register_tool("fetch")
class FetchTool:
    def __init__(
        self,
        *,
        max_bytes: int = 10 * 1024 * 1024,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if max_bytes <= 0 or not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("Fetch size and timeout limits must be positive and finite")
        self._max_bytes = max_bytes
        self._timeout = timeout_seconds
        self._transport = transport

    async def run(self, *, url: str) -> FetchResult:
        async with self._download(url, accept="text/html, application/xhtml+xml, text/plain") as (
            target,
            response,
        ):
            content_type = _content_type(response)
            if content_type in _PDF_TYPES:
                raise BinaryContentError("The response is not HTML or plain text")
            if content_type not in _HTML_TYPES and content_type != "text/plain":
                raise FetchError("The response is not HTML or plain text")
            body = await _read_body(response, self._max_bytes)
            text = _decode_text(body, response.encoding or "utf-8")
            if content_type in _HTML_TYPES:
                text = await asyncio.to_thread(_extract_html, text, str(target))
            if not text.strip():
                raise FetchError("The page contained no readable text")
            return FetchResult(url=str(target), text=text.strip(), content_type=content_type)

    async def download_pdf(self, *, url: str) -> tuple[str, bytes]:
        """Download a candidate PDF using the same bounds as HTML."""
        async with self._download(url, accept="application/pdf") as (target, response):
            if _content_type(response) not in _PDF_TYPES:
                raise FetchError("The response is not a PDF")
            body = await _read_body(response, self._max_bytes)
            return str(target), bytes(body)

    @asynccontextmanager
    async def _download(
        self, url: str, *, accept: str
    ) -> AsyncIterator[tuple[httpx.URL, httpx.Response]]:
        wall_timeout = asyncio.timeout(self._timeout + _CRAWL_WAIT_ALLOWANCE)
        try:
            async with wall_timeout, asyncio.timeout(self._timeout) as active_timeout:
                target = _validate_url(url)
                load_robots = partial(self._load_robots, active_timeout=active_timeout)
                for _ in range(_MAX_REDIRECTS + 1):
                    rules = await crawl_policy().rules_for(target, load_robots)
                    if not rules.allows(target):
                        raise FetchError("robots.txt disallows access to this source")
                    async with self._request(
                        target,
                        accept=accept,
                        active_timeout=active_timeout,
                        crawl_delay=rules.crawl_delay,
                    ) as response:
                        if response.status_code in _REDIRECT_STATUSES:
                            location = response.headers.get("Location")
                            if not location:
                                raise FetchError("The redirect has no destination")
                            target = _validate_url(target.join(location))
                            continue
                        if response.status_code in _RESTRICTED_STATUSES:
                            raise FetchError(
                                f"The server returned HTTP {response.status_code} (restricted source)"
                            )
                        response.raise_for_status()
                        yield target, response
                        return
                raise FetchError("The redirect limit was exceeded")
        except (TimeoutError, httpx.TimeoutException):
            if wall_timeout.expired():
                raise FetchError("The fetch deadline including crawl waits was exceeded") from None
            raise FetchError("The fetch deadline was exceeded") from None
        except httpx.InvalidURL:
            raise FetchError("The URL is invalid") from None
        except socket.gaierror:
            raise FetchError("The hostname could not be resolved") from None
        except httpx.HTTPStatusError as error:
            raise FetchError(f"The server returned HTTP {error.response.status_code}") from None
        except httpx.RequestError:
            raise FetchError("The page download failed") from None

    async def _load_robots(
        self, target: httpx.URL, *, active_timeout: asyncio.Timeout
    ) -> RobotsRules:
        for _ in range(_ROBOTS_REDIRECTS + 1):
            async with self._request(
                target, accept="text/plain", active_timeout=active_timeout
            ) as response:
                status = response.status_code
                if status in _REDIRECT_STATUSES:
                    location = response.headers.get("Location")
                    if not location:
                        raise FetchError("robots.txt redirect has no destination")
                    target = _validate_url(target.join(location))
                    continue
                if status in {401, 403, 404, 410}:
                    return RobotsRules()
                if not response.is_success:
                    raise FetchError(f"robots.txt is unavailable (HTTP {status})")
                rules = await _read_body(response, _ROBOTS_MAX_BYTES)
                return parse_robots(rules.decode("utf-8-sig", errors="replace"))
        raise FetchError("robots.txt redirect limit exceeded")

    @asynccontextmanager
    async def _request(
        self,
        target: httpx.URL,
        *,
        accept: str,
        active_timeout: asyncio.Timeout,
        crawl_delay: float = 0.0,
    ) -> AsyncIterator[httpx.Response]:
        for attempt in range(2):
            async with self._open_response(
                target, accept=accept, active_timeout=active_timeout, crawl_delay=crawl_delay
            ) as response:
                delay = _retry_delay(response)
                if (
                    response.status_code not in _RETRY_STATUSES
                    or attempt > 0
                    or delay > min(_MAX_RETRY_DELAY, self._timeout)
                ):
                    yield response
                    return
            await asyncio.sleep(delay)

    @asynccontextmanager
    async def _open_response(
        self,
        target: httpx.URL,
        *,
        accept: str,
        active_timeout: asyncio.Timeout,
        crawl_delay: float,
    ) -> AsyncIterator[httpx.Response]:
        host = target.raw_host.decode("ascii")
        addresses = await _resolve_public_addresses(host, _DEFAULT_PORTS[target.scheme])
        # A fresh client per hop prevents connection reuse between names sharing an IP.
        async with AsyncExitStack() as stack:
            client = await stack.enter_async_context(
                httpx.AsyncClient(
                    follow_redirects=False,
                    timeout=httpx.Timeout(
                        self._timeout, connect=min(_CONNECT_TIMEOUT, self._timeout)
                    ),
                    trust_env=False,
                    transport=self._transport,
                )
            )
            for address in addresses:
                await _wait_for_crawl_slot(target, crawl_delay, active_timeout)
                try:
                    response = await stack.enter_async_context(
                        client.stream(
                            "GET",
                            target.copy_with(host=str(address)),
                            headers={
                                "Host": target.netloc.decode("ascii"),
                                "Accept": accept,
                                "Accept-Encoding": "gzip, identity",
                                "User-Agent": USER_AGENT,
                            },
                            extensions={"sni_hostname": host.rstrip(".")},
                        )
                    )
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    continue
                yield response
                return
        raise FetchError("Could not connect to any verified address")


async def _wait_for_crawl_slot(
    target: httpx.URL, crawl_delay: float, active_timeout: asyncio.Timeout
) -> None:
    clock = asyncio.get_running_loop().time
    deadline = active_timeout.when()
    assert deadline is not None
    remaining = deadline - clock()
    if remaining <= 0:
        raise TimeoutError
    # The wall deadline still runs while this request waits for the host's next slot.
    active_timeout.reschedule(None)
    await crawl_policy().wait_turn(target, crawl_delay)
    active_timeout.reschedule(clock() + remaining)
