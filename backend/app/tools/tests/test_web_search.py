import json

import httpx
import pytest
import respx

from app.tools import ToolError, ToolRegistry, default_registry
from app.tools.web_search import SEARCH_URL, SearchResult, WebSearchTool


@respx.mock
async def test_registry_searches_and_normalizes_results(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    route = respx.post(SEARCH_URL).respond(
        json={
            "results": [
                {"url": "https://example.org/a", "title": "A", "content": "Excerpt", "score": 0.8},
                {"url": "https://example.org/b", "title": "B", "content": "Another", "score": 0.5},
            ]
        }
    )

    tool = default_registry.get("web_search")
    results = await tool.run(query=" EdgeFace ", max_results=1)

    assert results == [SearchResult("https://example.org/a", "A", "Excerpt", 0.8)]
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer test-key"
    assert json.loads(request.content) == {
        "query": "EdgeFace",
        "max_results": 1,
        "search_depth": "basic",
    }


async def test_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(ToolError, match="TAVILY_API_KEY"):
        await WebSearchTool().run(query="EdgeFace")


@pytest.mark.parametrize("query,max_results", [(" ", 5), ("EdgeFace", 0), ("EdgeFace", 21)])
async def test_invalid_input(query: str, max_results: int) -> None:
    with pytest.raises(ValueError):
        await WebSearchTool().run(query=query, max_results=max_results)


@respx.mock
async def test_provider_status_error_omits_response_body() -> None:
    respx.post(SEARCH_URL).respond(429, json={"detail": "test-key"})
    with pytest.raises(ToolError, match="returned HTTP 429") as error:
        await WebSearchTool(api_key="test-key").run(query="EdgeFace")
    assert "test-key" not in str(error.value)


@respx.mock
async def test_provider_timeout() -> None:
    respx.post(SEARCH_URL).mock(side_effect=httpx.ReadTimeout("timeout"))
    with pytest.raises(ToolError, match="timed out"):
        await WebSearchTool(api_key="test-key").run(query="EdgeFace")


@respx.mock
async def test_invalid_provider_response() -> None:
    respx.post(SEARCH_URL).respond(json={"results": None})
    with pytest.raises(ToolError, match="invalid response"):
        await WebSearchTool(api_key="test-key").run(query="EdgeFace")


def test_registry_supports_separate_instances_and_rejects_duplicates() -> None:
    registry = ToolRegistry()
    registry.register("test_search")(WebSearchTool)
    assert registry.get("test_search") is not registry.get("test_search")

    with pytest.raises(ValueError, match="already registered"):
        registry.register("test_search")(lambda: WebSearchTool(api_key="test-key"))
    with pytest.raises(KeyError, match="not registered"):
        default_registry.get("missing_tool")
