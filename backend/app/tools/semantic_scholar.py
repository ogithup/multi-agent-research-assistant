"""Search Semantic Scholar's Academic Graph API."""

import os

from pydantic import BaseModel, Field, ValidationError

from .academic import AcademicResult, request_metadata, validate_search
from .base import ToolError, register_tool

SEMANTIC_SCHOLAR_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
_FIELDS = "title,url,abstract,authors,year,citationCount,externalIds,openAccessPdf"


class _Author(BaseModel):
    name: str


class _OpenAccessPdf(BaseModel):
    url: str | None = None


class _Paper(BaseModel):
    title: str = Field(min_length=1)
    url: str = Field(min_length=1)
    abstract: str | None = None
    authors: list[_Author] | None = None
    year: int | None = None
    citation_count: int | None = Field(default=None, alias="citationCount", ge=0)
    external_ids: dict[str, str | int | None] | None = Field(default=None, alias="externalIds")
    open_access_pdf: _OpenAccessPdf | None = Field(default=None, alias="openAccessPdf")

    @property
    def doi(self) -> str | None:
        doi = (self.external_ids or {}).get("DOI")
        return doi if isinstance(doi, str) and doi else None


class _SearchResponse(BaseModel):
    data: list[_Paper] = Field(default_factory=list)


@register_tool("semantic_scholar")
class SemanticScholarTool:
    def __init__(self, *, api_key: str | None = None) -> None:
        self._api_key = api_key

    async def run(self, *, query: str, max_results: int = 5) -> list[AcademicResult]:
        query = validate_search(query, max_results)
        key = (
            self._api_key
            if self._api_key is not None
            else os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")
        )
        headers = {"Accept": "application/json"}
        if key.strip():
            headers["x-api-key"] = key.strip()
        payload = await request_metadata(
            "Semantic Scholar",
            SEMANTIC_SCHOLAR_URL,
            {"query": query, "limit": max_results, "fields": _FIELDS},
            headers,
        )
        try:
            response = _SearchResponse.model_validate_json(payload)
        except ValidationError:
            raise ToolError("Semantic Scholar returned an invalid response") from None
        return [
            AcademicResult(
                url=paper.url,
                title=paper.title,
                snippet=paper.abstract or "",
                score=1.0 / rank,
                doi=paper.doi,
                authors=tuple(author.name for author in paper.authors or []),
                year=paper.year,
                citation_count=paper.citation_count,
                pdf_url=(paper.open_access_pdf.url or None) if paper.open_access_pdf else None,
                arxiv_id=(
                    arxiv_id
                    if isinstance(arxiv_id := (paper.external_ids or {}).get("ArXiv"), str)
                    else None
                ),
            )
            for rank, paper in enumerate(response.data[:max_results], start=1)
        ]
