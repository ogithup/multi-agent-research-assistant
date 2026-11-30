import httpx
import pytest
import respx

from app.tools import ToolError, default_registry
from app.tools.arxiv import ARXIV_URL, ArxivTool
from app.tools.semantic_scholar import SEMANTIC_SCHOLAR_URL, SemanticScholarTool

_ATOM = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/2307.01838v2</id><title>EdgeFace</title>
<summary> Compact   model </summary><published>2023-07-04T00:00:00Z</published>
<author><name>First Author</name></author><author><name>Second Author</name></author>
<arxiv:doi>10.1000/edgeface</arxiv:doi></entry></feed>"""


@respx.mock
async def test_arxiv_normalizes_atom_and_encodes_terms() -> None:
    route = respx.get(ARXIV_URL).respond(text=_ATOM)

    assert isinstance(default_registry.get("arxiv"), ArxivTool)
    (result,) = await ArxivTool().run(query='EdgeFace "mobile"', max_results=1)

    assert result.url == "https://arxiv.org/abs/2307.01838v2"
    assert result.pdf_url == "https://arxiv.org/pdf/2307.01838v2"
    assert result.title == "EdgeFace"
    assert result.snippet == "Compact model"
    assert result.doi == "10.1000/edgeface"
    assert result.authors == ("First Author", "Second Author")
    assert result.year == 2023
    assert result.citation_count is None
    assert route.calls.last.request.url.params["search_query"] == "all:EdgeFace AND all:mobile"
    assert route.calls.last.request.url.params["max_results"] == "1"


@pytest.mark.parametrize("payload", ["broken", "<!DOCTYPE feed>" + _ATOM])
@respx.mock
async def test_arxiv_rejects_invalid_xml(payload: str) -> None:
    respx.get(ARXIV_URL).respond(text=payload)
    with pytest.raises(ToolError, match="arXiv returned"):
        await ArxivTool().run(query="EdgeFace")


@respx.mock
async def test_semantic_scholar_normalizes_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "test-key")
    route = respx.get(SEMANTIC_SCHOLAR_URL).respond(
        json={
            "data": [
                {
                    "title": "EdgeFace",
                    "url": "https://www.semanticscholar.org/paper/example",
                    "abstract": "Compact model",
                    "authors": [{"name": "First Author"}],
                    "year": 2023,
                    "citationCount": 14,
                    "externalIds": {"DOI": "10.1000/edgeface", "CorpusId": 259342000},
                    "openAccessPdf": {"url": "https://arxiv.org/pdf/2307.01838"},
                },
                {
                    "title": "Related work",
                    "url": "https://www.semanticscholar.org/paper/related",
                    "abstract": None,
                    "authors": None,
                    "externalIds": None,
                },
            ]
        }
    )
    assert isinstance(default_registry.get("semantic_scholar"), SemanticScholarTool)
    first, second = await SemanticScholarTool().run(query="EdgeFace", max_results=2)

    assert first.authors == ("First Author",)
    assert first.doi == "10.1000/edgeface"
    assert first.year == 2023 and first.citation_count == 14
    assert first.pdf_url == "https://arxiv.org/pdf/2307.01838"
    assert first.score > second.score
    assert second.snippet == "" and second.authors == ()
    assert second.year is None and second.citation_count is None and second.doi is None
    request = route.calls.last.request
    assert request.headers["x-api-key"] == "test-key"
    assert request.url.params["limit"] == "2"
    assert "citationCount" in request.url.params["fields"].split(",")


@respx.mock
async def test_semantic_scholar_reports_rate_limit_without_credentials() -> None:
    respx.get(SEMANTIC_SCHOLAR_URL).respond(429, json={"message": "test-key"})
    with pytest.raises(ToolError, match="HTTP 429") as exc:
        await SemanticScholarTool(api_key="test-key").run(query="EdgeFace")
    assert "test-key" not in str(exc.value)


@respx.mock
async def test_semantic_scholar_reports_timeout() -> None:
    respx.get(SEMANTIC_SCHOLAR_URL).mock(side_effect=httpx.ReadTimeout("timeout"))
    with pytest.raises(ToolError, match="timed out"):
        await SemanticScholarTool().run(query="EdgeFace")
