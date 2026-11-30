"""Download bounded public web pages and extract their main text."""

from __future__ import annotations

import asyncio
import math
import socket
import zlib
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address

import httpx
from trafilatura import extract

from .base import ToolError, register_tool

_DEFAULT_PORTS = {"http": 80, "https": 443}
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 3
_CONNECT_TIMEOUT = 3.0
_HTML_TYPES = {"text/html", "application/xhtml+xml"}
_PDF_TYPES = {"application/pdf", "application/octet-stream"}
_PUBLIC_IPV6_SPACE = IPv6Network("2000::/3")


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
                extracted = await asyncio.to_thread(
                    extract, text, url=str(target), include_comments=False
                )
                text = extracted or ""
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
        try:
            async with asyncio.timeout(self._timeout):
                target = _validate_url(url)
                for _ in range(_MAX_REDIRECTS + 1):
                    async with self._open_response(target, accept=accept) as response:
                        if response.status_code in _REDIRECT_STATUSES:
                            location = response.headers.get("Location")
                            if not location:
                                raise FetchError("The redirect has no destination")
                            target = _validate_url(target.join(location))
                            continue
                        response.raise_for_status()
                        yield target, response
                        return
                raise FetchError("The redirect limit was exceeded")
        except (TimeoutError, httpx.TimeoutException):
            raise FetchError("The fetch deadline was exceeded") from None
        except httpx.InvalidURL:
            raise FetchError("The URL is invalid") from None
        except socket.gaierror:
            raise FetchError("The hostname could not be resolved") from None
        except httpx.HTTPStatusError as error:
            raise FetchError(f"The server returned HTTP {error.response.status_code}") from None
        except httpx.RequestError:
            raise FetchError("The page download failed") from None

    @asynccontextmanager
    async def _open_response(
        self, target: httpx.URL, *, accept: str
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
                try:
                    response = await stack.enter_async_context(
                        client.stream(
                            "GET",
                            target.copy_with(host=str(address)),
                            headers={
                                "Host": target.netloc.decode("ascii"),
                                "Accept": accept,
                                "Accept-Encoding": "gzip, identity",
                            },
                            extensions={"sni_hostname": host.rstrip(".")},
                        )
                    )
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    continue
                yield response
                return
        raise FetchError("Could not connect to any verified address")
