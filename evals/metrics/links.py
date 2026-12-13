"""Kaynak linklerinin gerçekten açıldığını kontrol eder (NFR-08: uydurma kaynak %0).

Her URL için tek GET (yönlendirmeler izlenir). Sonuç:

- ok:      2xx. Sayfa metni (HTML → trafilatura, PDF → pymupdf) faithfulness için saklanır.
- blocked: 401/403/429/451/999. Sayfa var ama botları reddediyor; uydurma SAYILMAZ.
- broken:  404/410, DNS'te olmayan alan adı, geçersiz URL. Uydurma kaynak adayı.
- error:   zaman aşımı, 5xx, bağlantı hatası. Geçici olabilir; uydurma sayılmaz.

link_validity = ok / kontrol edilen, fabricated_rate = broken / kontrol edilen.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

LinkStatus = Literal["ok", "blocked", "broken", "error"]

BLOCKED_CODES = frozenset({401, 403, 405, 406, 429, 451, 999})
BROKEN_CODES = frozenset({400, 404, 410, 414})
MAX_BYTES = 3_000_000
MAX_TEXT_CHARS = 200_000
USER_AGENT = "Mozilla/5.0 (compatible; MARA-eval/1.0; +https://github.com/ogithup/multi-agent-research-assistant)"

_TAG = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>|<[^>]+>", re.S | re.I)


@dataclass(slots=True)
class LinkResult:
    url: str
    status: LinkStatus
    http_status: int | None = None
    final_url: str | None = None
    error: str | None = None
    text: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "status": self.status,
            "http_status": self.http_status,
            "final_url": self.final_url,
            "error": self.error,
            "text_chars": len(self.text),
        }


def source_url(source: dict[str, Any]) -> str | None:
    """API'nin SourceRead'i: url, yoksa doi → https://doi.org/<doi>."""
    url = (source.get("url") or "").strip()
    if url:
        return url
    doi = (source.get("doi") or "").strip()
    return f"https://doi.org/{doi}" if doi else None


def _unsafe(url: str) -> str | None:
    """Eval makinesinin iç ağına istek atmayalım (NFR-12'nin eval tarafı)."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return "invalid_url"
    host = parts.hostname
    if host == "localhost" or host.endswith(".local"):
        return "private_host"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
        return "private_host"
    return None


def extract_text(body: bytes, content_type: str) -> str:
    ctype = content_type.lower()
    if "pdf" in ctype or body[:5] == b"%PDF-":
        try:
            import fitz

            with fitz.open(stream=body, filetype="pdf") as doc:
                text = "\n".join(page.get_text() for page in doc.pages(0, min(len(doc), 40)))
        except Exception:
            return ""
        return text[:MAX_TEXT_CHARS]
    html = body.decode("utf-8", errors="replace")
    if "html" in ctype or "<html" in html[:2000].lower():
        text: str | None = None
        try:
            import trafilatura

            text = trafilatura.extract(html, include_tables=True, favor_recall=True)
        except Exception:
            text = None
        if not text:
            text = re.sub(r"\s+", " ", _TAG.sub(" ", html))
        return text[:MAX_TEXT_CHARS]
    return html[:MAX_TEXT_CHARS]


async def check_link(client: httpx.AsyncClient, url: str) -> LinkResult:
    if reason := _unsafe(url):
        return LinkResult(url, "broken", error=reason)
    try:
        async with client.stream("GET", url) as resp:
            code = resp.status_code
            final = str(resp.url)
            if code in BLOCKED_CODES:
                return LinkResult(url, "blocked", code, final)
            if code in BROKEN_CODES:
                return LinkResult(url, "broken", code, final)
            if code >= 400:
                return LinkResult(url, "error", code, final)
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size >= MAX_BYTES:
                    break
            text = extract_text(b"".join(chunks), resp.headers.get("content-type", ""))
            return LinkResult(url, "ok", code, final, text=text)
    except httpx.InvalidURL as exc:
        return LinkResult(url, "broken", error=f"invalid_url: {exc}")
    except httpx.ConnectError as exc:
        # DNS'te olmayan alan adı = büyük ihtimalle uydurma; diğer bağlantı hataları geçici.
        msg = str(exc).lower()
        dns = any(
            s in msg
            for s in (
                "name or service not known",
                "nodename nor servname",
                "getaddrinfo failed",
                "no address associated",
                "name resolution",
            )
        )
        return LinkResult(url, "broken" if dns else "error", error=f"connect: {exc}"[:200])
    except (httpx.TimeoutException, httpx.HTTPError) as exc:
        return LinkResult(url, "error", error=f"{type(exc).__name__}: {exc}"[:200])


def make_client(timeout_s: float = 15.0, **kwargs: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=timeout_s,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.5"},
        **kwargs,
    )


async def check_links(
    urls: Iterable[str], client: httpx.AsyncClient, *, concurrency: int = 8
) -> dict[str, LinkResult]:
    """Aynı URL bir kez kontrol edilir; sonuç URL'ye göre döner."""
    sem = asyncio.Semaphore(concurrency)
    uniq = list(dict.fromkeys(urls))

    async def one(u: str) -> LinkResult:
        async with sem:
            return await check_link(client, u)

    results = await asyncio.gather(*(one(u) for u in uniq))
    return dict(zip(uniq, results, strict=True))


@dataclass(slots=True)
class LinkScores:
    checked: int = 0
    ok: int = 0
    blocked: int = 0
    broken: int = 0
    error: int = 0
    link_validity: float | None = None
    fabricated_rate: float | None = None
    broken_urls: list[str] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "checked": self.checked,
            "ok": self.ok,
            "blocked": self.blocked,
            "broken": self.broken,
            "error": self.error,
            "link_validity": self.link_validity,
            "fabricated_rate": self.fabricated_rate,
            "broken_urls": self.broken_urls or [],
        }


def score_links(results: Iterable[LinkResult]) -> LinkScores:
    rs = list(results)
    s = LinkScores(checked=len(rs))
    for r in rs:
        setattr(s, r.status, getattr(s, r.status) + 1)
    if rs:
        s.link_validity = round(s.ok / len(rs), 4)
        s.fabricated_rate = round(s.broken / len(rs), 4)
    s.broken_urls = [r.url for r in rs if r.status == "broken"]
    return s
