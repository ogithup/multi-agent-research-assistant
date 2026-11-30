from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

from app.agents.base import AgentContext
from app.llm.fake import FakeLLM
from app.orchestrator.contracts import (
    AgentError,
    Evidence,
    ResearchPlan,
    Source,
    SourceCandidate,
    SubQuestion,
)
from app.orchestrator.registry import get_agent
from app.orchestrator.state import initial_state
from app.tools.fetch import BinaryContentError, FetchError
from app.tools.pdf import PdfPage, PdfResult


class _FixtureTools:
    def __init__(self, fetch: AsyncMock, pdf: AsyncMock) -> None:
        self._mocks = {"fetch": fetch, "pdf": pdf}

    def get(self, name: str) -> SimpleNamespace:
        return SimpleNamespace(run=self._mocks[name])


async def test_reader_handles_html_pdf_and_unavailable_sources() -> None:
    html_url = "https://paper.example/article"
    pdf_url = "https://paper.example/attachment"
    missing_url = "https://paper.example/missing"
    accuracy = "EdgeFace reached 99.73 percent on LFW."
    latency = "Latency was 8 ms on the reference hardware."

    async def fetch(*, url: str) -> dict[str, str]:
        if url == html_url:
            return {"text": f"Introduction\n{accuracy}"}
        if url == pdf_url:
            raise BinaryContentError("The response is not HTML or plain text")
        raise FetchError("The server returned HTTP 403")

    fetch_mock = AsyncMock(side_effect=fetch)
    pdf_mock = AsyncMock(return_value=PdfResult(pdf_url, (PdfPage(3, latency),)))
    ctx = AgentContext(llm=FakeLLM(), tools=_FixtureTools(fetch_mock, pdf_mock))
    state = initial_state(job_id="j1", user_id="u1", question="Compare face recognition")
    state["plan"] = ResearchPlan(
        sub_questions=[
            SubQuestion(id="q1", text="EdgeFace LFW", queries=["EdgeFace LFW"]),
            SubQuestion(id="q2", text="Latency", queries=["model latency"]),
        ]
    )
    state["candidates"] = [
        SourceCandidate(url=url, title=url, sub_question_id=question)
        for url, question in [
            (html_url, "q1"),
            (html_url, "q2"),
            (pdf_url, "q2"),
            (missing_url, "q1"),
        ]
    ]
    result = await get_agent("reader").run(state, ctx)

    assert fetch_mock.await_count == 3
    pdf_mock.assert_awaited_once_with(url=pdf_url)
    sources = {source.url: source for source in cast(list[Source], result["sources"])}
    assert not sources[missing_url].accessible
    assert [error.ref for error in cast(list[AgentError], result["errors"])] == [missing_url]
    evidence = cast(list[Evidence], result["evidence"])
    assert [(item.sub_question_id, item.quote, item.location) for item in evidence] == [
        ("q1", accuracy, "paragraph 2"),
        ("q2", latency, "page 3"),
    ]
    content_by_id = {source.id: source.content for source in sources.values()}
    assert all(item.quote in content_by_id[item.source_id] for item in evidence)


async def test_reader_attempts_canonical_arxiv_pdf_then_falls_back_to_abstract() -> None:
    abstract_url = "https://arxiv.org/abs/2307.01838"
    pdf_mock = AsyncMock(side_effect=FetchError("The server returned HTTP 403"))
    fetch_mock = AsyncMock(return_value={"text": "EdgeFace provides compact verification."})
    ctx = AgentContext(llm=FakeLLM(), tools=_FixtureTools(fetch_mock, pdf_mock))
    state = initial_state(job_id="j1", user_id="u1", question="EdgeFace verification")
    state["candidates"] = [
        SourceCandidate(url=abstract_url, title="EdgeFace", sub_question_id="q1")
    ]

    result = await get_agent("reader").run(state, ctx)

    pdf_mock.assert_awaited_once_with(url="https://arxiv.org/pdf/2307.01838")
    fetch_mock.assert_awaited_once_with(url=abstract_url)
    assert [source.url for source in cast(list[Source], result["sources"])] == [abstract_url]
    assert len(cast(list[Evidence], result["evidence"])) == 1
