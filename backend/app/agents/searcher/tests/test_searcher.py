import asyncio
import json
from dataclasses import dataclass
from typing import Any

import pytest
import respx

from app.agents.base import AgentContext
from app.agents.searcher.agent import SearcherAgent
from app.agents.searcher.normalization import canonical_url
from app.llm.fake import FakeLLM
from app.orchestrator.contracts import ResearchParams, ResearchPlan, SourceType, SubQuestion
from app.orchestrator.registry import get_agent
from app.orchestrator.state import initial_state
from app.tools.base import ToolError
from app.tools.semantic_scholar import SEMANTIC_SCHOLAR_URL, SemanticScholarTool


@dataclass
class SearchTool:
    results: list[dict[str, Any]]

    async def run(self, *, query: str, max_results: int) -> list[dict[str, Any]]:
        return self.results[:max_results]


class FailingTool:
    async def run(self, *, query: str, max_results: int) -> None:
        raise ToolError("Untrusted provider response")


async def test_rank_and_merge_url_and_doi_identity() -> None:
    state = initial_state(job_id="j", user_id="u", question="Compare EdgeFace variants")
    question = SubQuestion(id="q1", text=state["question"], queries=["EdgeFace"])
    llm = FakeLLM(
        {"searcher": {"queries": [" EdgeFace ", "EdgeFace benchmarks", "edgeface benchmarks"]}}
    )
    update = await SearcherAgent().run_sub_question(
        question,
        state,
        AgentContext(
            llm=llm,
            tools={
                "web_search": SearchTool(
                    [
                        {"url": "https://arxiv.org/abs/2307.01838?utm_source=api", "score": 0.95},
                        {"url": "https://example.org/results?version=1", "score": 0.7},
                        {"url": "https://example.org/results?version=2", "score": 0.4},
                    ]
                ),
                "arxiv": SearchTool(
                    [
                        {
                            "url": "https://arxiv.org/abs/2307.01838v2",
                            "pdf_url": "https://arxiv.org/pdf/2307.01838v2",
                            "doi": "doi:10.1234/EdgeFace",
                            "snippet": "ArXiv abstract",
                            "score": 0.5,
                        }
                    ]
                ),
                "semantic_scholar": SearchTool(
                    [{"url": "https://dx.doi.org/10.1234%2FEDGEFACE", "score": 0.85}]
                ),
            },
        ),
    )

    assert not update["errors"]
    candidates = update["candidates"]
    assert [candidate.score for candidate in candidates] == [0.95, 0.7, 0.4]
    source = candidates[0]
    assert source.url == "https://arxiv.org/pdf/2307.01838v2"
    assert source.doi == "10.1234/edgeface"
    assert source.source_type is SourceType.ARXIV
    assert source.snippet == "ArXiv abstract"
    assert source.sub_question_id == question.id
    prompt = json.loads(llm.calls[0]["prompt"])
    assert prompt["planned_queries"] == ["EdgeFace"]
    assert llm.calls[0]["role"] == "searcher"


async def test_missing_provider_and_failed_query_keep_local_results() -> None:
    state = initial_state(job_id="j", user_id="u", question="compare models")
    result = await get_agent("searcher").run(
        state,
        AgentContext(
            llm=FakeLLM(),
            tools={
                "web_search": SearchTool([{"url": "https://example.org/paper", "title": "Paper"}]),
                "arxiv": FailingTool(),
            },
        ),
    )

    assert [candidate.title for candidate in result["candidates"]] == ["Paper"]
    assert {error.message for error in result["errors"]} == {
        "semantic_scholar unavailable",
        "Query generation failed (KeyError)",
        "arxiv search failed (ToolError)",
    }
    assert not state["candidates"]


@pytest.mark.parametrize(
    ("arxiv_id", "open_access_pdf", "preprint_doi", "merged"),
    [
        (None, "https://arxiv.org/pdf/2307.01838", None, True),
        ("2307.01838v1", None, "10.48550/arXiv.2307.01838", True),
        ("2307.01839", "https://arxiv.org/pdf/2307.01838", None, False),
        (None, "https://arxiv.org.example.com/pdf/2307.01838", None, False),
        (None, "https://arxiv.org:8443/pdf/2307.01838", None, False),
    ],
    ids=["open-access", "external-id", "conflicting-metadata", "lookalike-host", "custom-port"],
)
@respx.mock
async def test_merge_preprint_with_semantic_scholar_publication(
    arxiv_id: str | None,
    open_access_pdf: str | None,
    preprint_doi: str | None,
    merged: bool,
) -> None:
    publication_doi = "10.1109/TBIOM.2024.3352164"
    respx.get(SEMANTIC_SCHOLAR_URL).respond(
        json={
            "data": [
                {
                    "title": "EdgeFace",
                    "url": "https://www.semanticscholar.org/paper/abc",
                    "externalIds": {"DOI": publication_doi, "ArXiv": arxiv_id},
                    "openAccessPdf": {"url": open_access_pdf},
                }
            ]
        }
    )
    state = initial_state(
        job_id="j",
        user_id="u",
        question="EdgeFace",
        params=ResearchParams(source_types=[SourceType.ARXIV, SourceType.SEMANTIC_SCHOLAR]),
    )
    pdf_url = "https://arxiv.org/pdf/2307.01838v2"
    result = await SearcherAgent().run(
        state,
        AgentContext(
            llm=FakeLLM({"searcher": {"queries": ["EdgeFace"]}}),
            tools={
                "arxiv": SearchTool(
                    [
                        {
                            "url": "https://arxiv.org/abs/2307.01838v2",
                            "pdf_url": pdf_url,
                            "title": "EdgeFace",
                            "doi": preprint_doi,
                            "score": 1.0,
                        }
                    ]
                ),
                "semantic_scholar": SemanticScholarTool(api_key=""),
            },
        ),
    )

    assert not result["errors"]
    candidates = result["candidates"]
    assert len(candidates) == (1 if merged else 2)
    preprint = candidates[0]
    assert preprint.url == pdf_url
    assert preprint.source_type is SourceType.ARXIV
    if merged:
        assert preprint.doi == publication_doi.lower()
    else:
        assert preprint.doi is None
        assert candidates[1].doi == publication_doi.lower()


async def test_planned_questions_search_concurrently_and_filter_sources() -> None:
    waiting: set[str] = set()
    both_searches_started = asyncio.Event()

    class ParallelTool:
        async def run(self, *, query: str, max_results: int) -> list[dict[str, str]]:
            waiting.add(query)
            if {"model 1", "model 2"} <= waiting:
                both_searches_started.set()
            await both_searches_started.wait()
            return [{"url": "https://example.org/both"}]

    state = initial_state(
        job_id="j",
        user_id="u",
        question="compare models",
        params=ResearchParams(source_types=[SourceType.WEB]),
    )
    state["plan"] = ResearchPlan(
        sub_questions=[
            SubQuestion(
                id=f"q{i}", text=f"model {i}", queries=[f"model {i}"], source_types=[SourceType.WEB]
            )
            for i in (1, 2)
        ]
    )
    async with asyncio.timeout(2):
        result = await SearcherAgent().run(
            state,
            AgentContext(
                llm=FakeLLM({"searcher": {"queries": ["model details"]}}),
                tools={"web_search": ParallelTool(), "arxiv": FailingTool()},
            ),
        )

    assert not result["errors"]
    assert [candidate.sub_question_id for candidate in result["candidates"]] == ["q1", "q2"]
    assert waiting == {"model 1", "model 2", "model details"}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://EXAMPLE.org:443/paper/?q=1&utm_medium=search#abstract", "example.org/paper?q=1"),
        ("http://export.arxiv.org/pdf/hep-th/9901001v3.pdf", "arxiv.org/abs/hep-th/9901001"),
        ("https://example.org/paper?v=2&x=1", "example.org/paper?v=2&x=1"),
        ("https://user:password@example.org/paper", None),
        ("javascript:document.write('hello')", None),
    ],
)
def test_canonical_url(url: str, expected: str | None) -> None:
    assert canonical_url(url) == expected
