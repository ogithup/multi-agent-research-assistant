from typing import Any

import pytest

from app.agents.analyst.agent import to_analysis
from app.agents.analyst.schemas import AnalystOutput, Finding, TableCell, TableRow
from app.agents.base import AgentContext
from app.agents.writer.report_v1 import (
    TITLES,
    build_citation_map,
    render_table,
    run_v1,
    strip_invalid_citations,
)
from app.llm import FakeLLM
from app.llm.gateway import BudgetExceededError
from app.orchestrator.contracts import (
    AgentEvent,
    Analysis,
    ComparisonTable,
    Contradiction,
    Evidence,
    Source,
)
from app.orchestrator.contracts import Finding as ContractFinding
from app.orchestrator.registry import get_agent
from app.orchestrator.state import ResearchState, initial_state


def make_state(analysis: Analysis | None = None) -> ResearchState:
    state = initial_state(job_id="j", user_id="u", question="EdgeFace vs GhostFaceNet")
    state["analysis"] = analysis or Analysis(
        findings=[ContractFinding(text="EdgeFace daha küçük", evidence_ids=["e1"])],
        table=ComparisonTable(
            columns=["Metrik", "EdgeFace", "GhostFaceNet"],
            rows=[["LFW", "99.7%", "99.6%"]],
            row_citations=[["e1", "e2"]],
        ),
        contradictions=[
            Contradiction(
                topic="EdgeFace — LFW", evidence_ids=["e1", "e2"], note="Değerler farklı."
            )
        ],
        unknowns=["IJB-C bulunamadı"],
    )
    state["evidence"] = [
        Evidence(id="e1", source_id="s1", sub_question_id="q1", quote="a"),
        Evidence(id="e2", source_id="s2", sub_question_id="q1", quote="b"),
    ]
    state["sources"] = [
        Source(id="s1", title="EdgeFace paper", url="https://arxiv.org/abs/1"),
        Source(id="s2", title="Ghost paper", url="", doi="10.1000/abc"),
        Source(
            id="s3",
            title="Closed",
            url="https://paywall.example",
            accessible=False,
            error="HTTP 403",
        ),
    ]
    return state


def test_table_cells_carry_their_own_citations() -> None:
    state = make_state()
    analysis = state["analysis"]
    assert analysis is not None and analysis.table is not None
    table = analysis.table.model_copy(update={"cell_citations": [[[], ["e1"], ["e2"]]]})

    md = render_table(table, build_citation_map(state), TITLES["tr"])

    assert "| Metrik | EdgeFace | GhostFaceNet |" in md
    assert "Kaynaklar" not in md
    assert "| LFW | 99.7% [1] | 99.6% [2] |" in md


def _ctx(events: list[AgentEvent], llm: FakeLLM | None = None) -> AgentContext:
    async def sink(event: AgentEvent) -> None:
        events.append(event)

    fake = llm or FakeLLM({"writer": "Özet metni [1] ve uydurma [9]."})
    return AgentContext(llm=fake, emit=sink)


def test_strip_invalid_citations() -> None:
    assert strip_invalid_citations("a [1] b [9]", {1}) == "a [1] b "


def test_table_has_columns_and_a_citation_column() -> None:
    state = make_state()
    assert state["analysis"] is not None
    md = render_table(state["analysis"].table, build_citation_map(state), TITLES["tr"])
    assert "| Metrik | EdgeFace | GhostFaceNet | Kaynaklar |" in md
    assert "| LFW | 99.7% | 99.6% | [1][2] |" in md
    assert render_table(None, build_citation_map(state), TITLES["en"]) == "None."


async def test_full_report_sections_and_streaming() -> None:
    events: list[AgentEvent] = []
    result = await run_v1(make_state(), _ctx(events))
    report = result["report"]
    for heading in [
        "## Özet",
        "## Yöntem",
        "## Bulgular",
        "## Karşılaştırma Tablosu",
        "## Bilinmeyenler ve Çelişkiler",
        "## Erişilemeyen Kaynaklar",
        "## Sınırlılıklar",
        "## Kaynakça",
    ]:
        assert heading in report.markdown
    assert "- EdgeFace daha küçük [1]" in report.markdown
    assert "[9]" not in report.markdown  # invented citation removed
    assert "https://paywall.example — HTTP 403" in report.markdown
    assert "https://doi.org/10.1000/abc" in report.markdown
    assert [e.type for e in events] == ["report_delta"] * 9
    assert str(events[0].data["markdown"]).startswith("# EdgeFace") and "ts" in events[0].data
    assert report.inaccessible_sources == ["https://paywall.example"]
    assert [c.n for c in report.citations] == [1, 2] and report.partial is False


async def test_writer_agent_uses_v1_with_analysis_and_v0_without() -> None:
    writer = get_agent("writer")
    events: list[AgentEvent] = []
    with_analysis = await writer.run(make_state(), _ctx(events))
    assert "## Karşılaştırma Tablosu" in with_analysis["report"].markdown and events

    empty = make_state(Analysis())
    llm = FakeLLM({"writer": "## Özet\nv0 gövdesi [1]"})
    v0 = await writer.run(empty, _ctx([], llm))
    assert "v0 gövdesi" in v0["report"].markdown
    assert "## Karşılaştırma Tablosu" not in v0["report"].markdown


async def test_llm_failure_falls_back_to_code_sections() -> None:
    def boom(prompt: str) -> Any:
        raise RuntimeError("down")

    result = await run_v1(make_state(), _ctx([], FakeLLM({"writer": boom})))
    assert "## Karşılaştırma Tablosu" in result["report"].markdown


async def test_spent_budget_stops_the_job() -> None:
    def spent(prompt: str) -> Any:
        raise BudgetExceededError(spent=1.0, budget=1.0)

    with pytest.raises(BudgetExceededError):
        await run_v1(make_state(), _ctx([], FakeLLM({"writer": spent})))


async def test_analyst_output_renders_through_the_writer() -> None:
    output = AnalystOutput(
        findings=[Finding(statement="EdgeFace is small", evidence_ids=["e1"])],
        table_rows=[
            TableRow(
                metric="LFW",
                cells=[
                    TableCell(subject="EdgeFace", value="99.73%", evidence_ids=["e1"]),
                    TableCell(subject="GhostFaceNet", value="99.7%", evidence_ids=["e2"]),
                ],
            )
        ],
    )
    result = await run_v1(make_state(to_analysis(output, "tr")), _ctx([]))
    markdown = result["report"].markdown
    assert "- EdgeFace is small [1]" in markdown
    assert "| LFW | 99.73% [1] | 99.7% [2] |" in markdown
    assert "None" not in markdown.split("## Bulgular")[1].split("## Karşılaştırma")[0]
