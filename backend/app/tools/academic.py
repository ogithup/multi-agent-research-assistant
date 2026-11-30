"""Common result contract for academic search providers."""

import asyncio
from dataclasses import dataclass

import httpx

from .base import ToolError

_TIMEOUT_SECONDS = 10.0
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class AcademicResult:
    url: str
    title: str
    snippet: str
    score: float
    doi: str | None = None
    authors: tuple[str, ...] = ()
    year: int | None = None
    citation_count: int | None = None
    pdf_url: str | None = None
    arxiv_id: str | None = None


def validate_search(query: str, max_results: int) -> str:
    query = query.strip()
    if not query:
        raise ValueError("query must not be blank")
    if type(max_results) is not int or not 1 <= max_results <= 20:
        raise ValueError("max_results must be an integer between 1 and 20")
    return query


async def request_metadata(
    provider: str, endpoint: str, params: dict[str, str | int], headers: dict[str, str]
) -> bytes:
    try:
        async with (
            asyncio.timeout(_TIMEOUT_SECONDS),
            httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, trust_env=False) as client,
            client.stream("GET", endpoint, params=params, headers=headers) as response,
        ):
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                    raise ToolError(f"{provider} response exceeds the size limit")
                body.extend(chunk)
    except (TimeoutError, httpx.TimeoutException):
        raise ToolError(f"{provider} search timed out") from None
    except httpx.HTTPStatusError as exc:
        raise ToolError(f"{provider} search returned HTTP {exc.response.status_code}") from None
    except httpx.HTTPError:
        raise ToolError(f"{provider} search request failed") from None
    return bytes(body)
