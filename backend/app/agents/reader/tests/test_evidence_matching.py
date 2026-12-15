from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agents.base import AgentContext
from app.llm.fake import FakeLLM
from app.llm.gateway import BudgetExceededError, LLMProviderError
from app.orchestrator.contracts import ResearchParams, ResearchPlan, SourceCandidate, SubQuestion
from app.orchestrator.registry import get_agent
from app.orchestrator.state import ResearchState, initial_state
from app.tools.pdf import PdfPage, PdfResult

_PDF = "https://papers.example/edgeface.pdf"
_HTML = "https://papers.example/benchmarks"
_ACCURACY = "EdgeFace achieved 99.73% LFW accuracy."
_PARAMETERS = "The parameter count was 1.77 million."
_APPENDIX = "The model size was 7.17 MB."
_REFERENCES = "An earlier paper reported LFW accuracy and parameter count."
_SECOND_SOURCE = "An independent evaluation measured 99.68% LFW accuracy."
_GENERAL = "This face recognition model was released in 2023."
_READER_TERMS = {"terms": ["LFW accuracy", "parameter count", "model size"]}
_TURKISH = "Yüz tanıma başarımı ve ağın kaç katsayı kullandığı nedir?"
_TURKISH_QUERIES = ["yüz tanıma başarımı", "ağdaki katsayı sayısı"]
_ENGLISH = "How well does the network perform, and how compact is it?"
_ENGLISH_QUERIES = ["network performance and compactness"]


def _reader_case(
    question: str,
    queries: list[str],
    llm: FakeLLM,
    *,
    lang: str = "en",
    second_source: bool = False,
) -> tuple[ResearchState, AgentContext]:
    state = initial_state(
        job_id="j1", user_id="u1", question=question, params=ResearchParams(lang=lang)
    )
    state["plan"] = ResearchPlan(
        sub_questions=[SubQuestion(id="q1", text=question, queries=queries)]
    )
    urls = [_PDF, _HTML] if second_source else [_PDF]
    state["candidates"] = [
        SourceCandidate(url=url, title="EdgeFace", sub_question_id="q1") for url in urls
    ]
    pdf = PdfResult(
        _PDF,
        (
            PdfPage(3, f"{_GENERAL}\n\n{_ACCURACY}"),
            PdfPage(4, f"{_PARAMETERS}\n\nReferences\n\n{_REFERENCES}"),
            PdfPage(5, _REFERENCES),
            PdfPage(6, f"Appendix A Supplementary results\n\n{_APPENDIX}"),
        ),
    )
    tools = {
        "pdf": SimpleNamespace(run=AsyncMock(return_value=pdf)),
        "fetch": SimpleNamespace(run=AsyncMock(return_value={"text": _SECOND_SOURCE})),
    }
    return state, AgentContext(llm=llm, tools=tools)


async def test_reader_matches_turkish_sub_question_once_for_two_english_sources() -> None:
    llm = FakeLLM({"reader": _READER_TERMS})
    state, ctx = _reader_case(_TURKISH, _TURKISH_QUERIES, llm, lang="tr", second_source=True)

    result = await get_agent("reader").run(state, ctx)

    assert not result["errors"]
    assert [call["role"] for call in llm.calls] == ["reader"]
    assert llm.calls[0]["prompt"] == f"<document>\n{_TURKISH}\n</document>"
    evidence = {(item.quote, item.location, item.sub_question_id) for item in result["evidence"]}
    assert evidence == {
        (_ACCURACY, "page 3", "q1"),
        (_PARAMETERS, "page 4", "q1"),
        (_APPENDIX, "page 6", "q1"),
        (_SECOND_SOURCE, "paragraph 1", "q1"),
    }
    contents = {source.id: source.content for source in result["sources"]}
    assert all(item.quote in contents[item.source_id] for item in result["evidence"])


async def test_reader_uses_matching_english_planner_queries_without_llm() -> None:
    llm = FakeLLM({"reader": _READER_TERMS})
    state, ctx = _reader_case(_ENGLISH, ["Türkiye LFW accuracy", "model parameter count"], llm)

    result = await get_agent("reader").run(state, ctx)

    assert not llm.calls
    evidence = {(item.quote, item.location) for item in result["evidence"]}
    assert (_ACCURACY, "page 3") in evidence
    assert (_PARAMETERS, "page 4") in evidence
    assert all(quote != _REFERENCES for quote, _ in evidence)
    assert all(quote != _GENERAL for quote, _ in evidence)


async def test_reader_generates_terms_when_english_planner_has_no_match() -> None:
    llm = FakeLLM({"reader": _READER_TERMS})
    state, ctx = _reader_case(_ENGLISH, _ENGLISH_QUERIES, llm, second_source=True)

    result = await get_agent("reader").run(state, ctx)

    assert [call["role"] for call in llm.calls] == ["reader"]
    assert {_ACCURACY, _PARAMETERS, _SECOND_SOURCE} <= {item.quote for item in result["evidence"]}


async def test_reader_keeps_read_sources_when_term_generation_fails() -> None:
    def fail(_prompt: str) -> str:
        raise LLMProviderError("Test failure")

    llm = FakeLLM({"reader": fail})
    state, ctx = _reader_case("What was the LFW accuracy?", _ENGLISH_QUERIES, llm)

    result = await get_agent("reader").run(state, ctx)

    assert [call["role"] for call in llm.calls] == ["reader"]
    assert [item.quote for item in result["evidence"]] == [_ACCURACY]
    (source,) = result["sources"]
    assert source.accessible
    assert _ACCURACY in source.content


async def test_reader_propagates_the_llm_budget_limit() -> None:
    def fail(_prompt: str) -> str:
        raise BudgetExceededError(spent=1.0, budget=1.0)

    llm = FakeLLM({"reader": fail})
    state, ctx = _reader_case(_ENGLISH, _ENGLISH_QUERIES, llm)

    with pytest.raises(BudgetExceededError):
        await get_agent("reader").run(state, ctx)
    assert [call["role"] for call in llm.calls] == ["reader"]
