from __future__ import annotations

from app.agents.writer.report_v1 import TITLES, build_citation_map, render_findings, run_v1
from app.agents.writer.tests.test_report_v1 import make_state
from app.agents.writer.tests.test_safety import _ctx
from app.llm import FakeLLM
from app.orchestrator.contracts import Analysis, Finding
from app.orchestrator.state import ResearchState


def _state(quote1: str, content1: str) -> ResearchState:
    state = make_state(
        Analysis(
            findings=[
                Finding(text="EdgeFace reaches 99.7% on LFW", evidence_ids=["e1"]),
                Finding(text="Ghost reaches 99.6% on LFW", evidence_ids=["e2"]),
            ]
        )
    )
    state["evidence"][0] = state["evidence"][0].model_copy(update={"quote": quote1})
    state["sources"][0] = state["sources"][0].model_copy(update={"content": content1})
    return state


def test_quote_missing_from_its_source_gets_no_marker() -> None:
    state = _state(
        "EdgeFace reaches 99.9 percent on LFW", "A paper about face models and nothing else here."
    )
    cmap = build_citation_map(state)
    assert cmap.unsupported == {"e1"}
    analysis = state["analysis"]
    assert analysis is not None
    md = render_findings(analysis, cmap, TITLES["en"])
    assert "- EdgeFace reaches 99.7% on LFW\n" in md + "\n"
    assert "Ghost reaches 99.6% on LFW [1]" in md


def test_quote_found_in_source_keeps_its_marker() -> None:
    quote = "EdgeFace reaches 99.7 percent on LFW in our tests"
    state = _state(quote, f"Intro. {quote}. Outro.")
    cmap = build_citation_map(state)
    assert cmap.unsupported == set()
    analysis = state["analysis"]
    assert analysis is not None
    assert "EdgeFace reaches 99.7% on LFW [1]" in render_findings(analysis, cmap, TITLES["en"])


def test_source_without_text_is_not_judged() -> None:
    assert build_citation_map(_state("anything", "")).unsupported == set()


async def test_removed_source_is_not_in_the_bibliography() -> None:
    state = _state(
        "EdgeFace reaches 99.9 percent on LFW", "A paper about face models and nothing else here."
    )
    state["analysis"] = Analysis(
        findings=[Finding(text="EdgeFace reaches 99.7% on LFW", evidence_ids=["e1"])]
    )
    md = (await run_v1(state, _ctx(FakeLLM({"writer": "Özet."}))))["report"].markdown
    assert "EdgeFace paper" not in md.split("## Kaynakça")[1]
