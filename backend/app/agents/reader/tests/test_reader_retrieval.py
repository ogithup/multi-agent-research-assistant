from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.agents.base import AgentContext
from app.llm.fake import FakeLLM
from app.orchestrator.contracts import ResearchPlan, SourceCandidate, SubQuestion
from app.orchestrator.registry import get_agent
from app.orchestrator.state import initial_state
from app.rag.retriever import RetrievedChunk
from app.tools.pdf import PdfPage, PdfResult

_URL = "https://paper.example/article.pdf"
_UNRELATED_URL = "https://paper.example/another-source.pdf"
_QUOTES = [
    "Trial A achieved 97.00% LFW accuracy.",
    "Trial B achieved 98.00% LFW accuracy.",
    "Trial C achieved 99.00% LFW accuracy.",
    "Trial D achieved 99.73% LFW accuracy.",
]
_REFERENCES = "Reference report measured 99.99% LFW accuracy."


@pytest.mark.parametrize("unavailable", [False, True])
async def test_reader_prefers_verified_retrieval_and_retains_local_fallback(
    unavailable: bool,
) -> None:
    question = SubQuestion(
        id="q1", text="Which trial had the best LFW accuracy?", queries=["LFW accuracy"]
    )
    state = initial_state(job_id="j1", user_id="u1", question=question.text)
    state["plan"] = ResearchPlan(sub_questions=[question])
    state["candidates"] = [SourceCandidate(url=_URL, title="Paper", sub_question_id="q1")]
    pdf = PdfResult(
        _URL,
        (
            PdfPage(1, "\n\n".join(_QUOTES[:3]) + "\n\nReferences\n\n" + _REFERENCES),
            PdfPage(2, "Appendix A\n\n" + _QUOTES[3]),
        ),
    )
    llm = FakeLLM()
    search = AsyncMock(
        return_value=[
            RetrievedChunk("x", "s", _UNRELATED_URL, _QUOTES[0], 1, 1.0),
            RetrievedChunk("y", "s", _URL, _REFERENCES, 1, 1.0),
            RetrievedChunk("z", "s", _URL, _QUOTES[3], 1, 1.0),
            RetrievedChunk("a", "s", _URL, _QUOTES[3], 2, 0.1),
        ],
        side_effect=SQLAlchemyError("migration not available") if unavailable else None,
    )
    ctx = AgentContext(
        llm=llm,
        tools={"pdf": SimpleNamespace(run=AsyncMock(return_value=pdf))},
        retriever=SimpleNamespace(search=search),
    )

    result = await get_agent("reader").run(state, ctx)

    search.assert_awaited_once_with(question.text, job_id="j1")
    assert not llm.calls
    assert not result["errors"]
    evidence = [(item.quote, item.location) for item in result["evidence"]]
    if unavailable:
        assert evidence == [(quote, "page 1") for quote in _QUOTES[:3]]
    else:
        assert evidence == [(_QUOTES[3], "page 2"), *[(quote, "page 1") for quote in _QUOTES[:2]]]
