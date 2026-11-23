"""Tavily-backed web search for research source candidates."""

import asyncio
import os
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, Field, ValidationError

from .base import ToolError, register_tool

SEARCH_URL = "https://api.tavily.com/search"
REQUEST_TIMEOUT = 10.0


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str
    snippet: str
    score: float


class _TavilyResult(BaseModel):
    url: str = Field(min_length=1)
    title: str
    content: str
    score: float = Field(ge=0, le=1)


class _TavilyResponse(BaseModel):
    results: list[_TavilyResult]


@register_tool("web_search")
class WebSearchTool:
    """Normalize Tavily results to the fields expected by the research graph."""

    def __init__(self, *, api_key: str | None = None) -> None:
        self._api_key = api_key

    async def run(self, *, query: str, max_results: int = 5) -> list[SearchResult]:
        query = query.strip()
        if not query:
            raise ValueError("query must not be blank")
        if type(max_results) is not int or not 1 <= max_results <= 20:
            raise ValueError("max_results must be an integer between 1 and 20")
        key = self._api_key if self._api_key is not None else os.getenv("TAVILY_API_KEY", "")
        if not key.strip():
            raise ToolError("TAVILY_API_KEY is required for web search")

        try:
            async with (
                asyncio.timeout(REQUEST_TIMEOUT),
                httpx.AsyncClient(
                    timeout=REQUEST_TIMEOUT,
                    trust_env=False,
                ) as client,
            ):
                response = await client.post(
                    SEARCH_URL,
                    headers={"Authorization": f"Bearer {key.strip()}"},
                    json={
                        "query": query,
                        "max_results": max_results,
                        "search_depth": "basic",
                    },
                )
                response.raise_for_status()
            payload = _TavilyResponse.model_validate_json(response.content)
        except (TimeoutError, httpx.TimeoutException):
            raise ToolError("Tavily search timed out") from None
        except httpx.HTTPStatusError as exc:
            raise ToolError(f"Tavily search returned HTTP {exc.response.status_code}") from None
        except httpx.HTTPError:
            raise ToolError("Tavily search request failed") from None
        except ValidationError:
            raise ToolError("Tavily search returned an invalid response") from None

        return [
            SearchResult(
                url=result.url, title=result.title, snippet=result.content, score=result.score
            )
            for result in payload.results[:max_results]
        ]
