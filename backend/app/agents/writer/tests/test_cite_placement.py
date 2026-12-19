from __future__ import annotations

from app.agents.writer.report_v1 import run_v1, with_cite
from app.agents.writer.tests.test_report_v1 import make_state
from app.agents.writer.tests.test_safety import _ctx
from app.llm import FakeLLM
from app.orchestrator.contracts import Analysis, Contradiction, Finding


def test_marker_goes_before_the_final_period() -> None:
    assert (
        with_cite("EdgeFace reaches 99.7% on LFW.", "[1]") == "EdgeFace reaches 99.7% on LFW [1]."
    )
    assert with_cite("Çok küçük...", "[1][2]") == "Çok küçük [1][2]..."
    assert with_cite("no period", "[3]") == "no period [3]"


def test_without_markers_the_text_is_unchanged() -> None:
    assert with_cite("Plain sentence.", "") == "Plain sentence."


async def test_report_keeps_markers_inside_the_sentence() -> None:
    analysis = Analysis(
        findings=[Finding(text="EdgeFace reaches 99.7% on LFW.", evidence_ids=["e1"])],
        contradictions=[
            Contradiction(topic="LFW", evidence_ids=["e1", "e2"], note="99.7% vs 99.6%.")
        ],
    )
    markdown = (await run_v1(make_state(analysis), _ctx(FakeLLM({"writer": "Özet [1]."}))))[
        "report"
    ].markdown
    assert "- EdgeFace reaches 99.7% on LFW [1]." in markdown
    assert "**LFW**: 99.7% vs 99.6% [1][2]." in markdown
    assert ". [1]" not in markdown
