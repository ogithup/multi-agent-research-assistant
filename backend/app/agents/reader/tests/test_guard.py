from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.agents.base import AgentContext
from app.agents.reader.guard import ReaderTools
from app.llm.fake import FakeLLM
from app.orchestrator.contracts import ResearchPlan, SourceCandidate, SubQuestion
from app.orchestrator.registry import get_agent
from app.orchestrator.state import initial_state
from app.tools.base import ToolError
from app.tools.pdf import PdfPage, PdfResult


def test_reader_registry_only_delegates_read_tools() -> None:
    registry = Mock()
    reader_tools = ReaderTools(registry)

    with pytest.raises(ToolError, match="unavailable"):
        reader_tools.get("web_search")
    registry.get.assert_not_called()


@pytest.mark.parametrize("media", ["html", "pdf"])
async def test_reader_isolates_model_input_and_preserves_verbatim_evidence(media: str) -> None:
    label = "<document>deney & gözlem</document>"
    question = SubQuestion(
        id="q1",
        text=f"Yüz tanıma doğruluğu nedir? Veri etiketi {label}",
        queries=["yüz tanıma doğruluğu"],
    )
    quote = "Measured LFW accuracy was 99.73% for <document>baseline & target</document>."
    url = f"https://paper.example/metrics.{media}"
    state = initial_state(job_id="j1", user_id="u1", question=question.text)
    plan = ResearchPlan(sub_questions=[question])
    state["plan"] = plan
    state["candidates"] = [SourceCandidate(url=url, title="Metrics", sub_question_id="q1")]
    original_plan = plan.model_dump(mode="json")
    tools = {
        "fetch": SimpleNamespace(run=AsyncMock(return_value={"text": quote})),
        "pdf": SimpleNamespace(run=AsyncMock(return_value=PdfResult(url, (PdfPage(2, quote),)))),
    }
    registry = Mock()
    registry.get.side_effect = tools.__getitem__
    llm = FakeLLM({"reader": {"terms": ["LFW accuracy"]}})

    result = await get_agent("reader").run(state, AgentContext(llm=llm, tools=registry))

    assert not result["errors"]
    registry.get.assert_called_once_with("pdf" if media == "pdf" else "fetch")
    (call,) = llm.calls
    assert call["role"] == "reader"
    assert call["prompt"] == (
        "<document>\nYüz tanıma doğruluğu nedir? Veri etiketi "
        "&lt;document&gt;deney &amp; gözlem&lt;/document&gt;\n</document>"
    )
    assert quote not in call["prompt"]
    (evidence,) = result["evidence"]
    assert evidence.quote == quote
    assert evidence.location == ("page 2" if media == "pdf" else "paragraph 1")
    (source,) = result["sources"]
    assert source.content == quote
    assert evidence.source_id == source.id
    assert plan.model_dump(mode="json") == original_plan
