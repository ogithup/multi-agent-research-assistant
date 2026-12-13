from __future__ import annotations

from typing import Any

import pytest

from app.agents.critic.agent import CriticAgent, decide, missing_numbers
from app.agents.critic.schemas import ClaimCheck, CriticOutput
from app.llm.gateway import BudgetExceededError
from app.orchestrator.contracts import (
    Analysis,
    ComparisonTable,
    Critique,
    CritiqueVerdict,
    Evidence,
    Finding,
    ResearchParams,
    Source,
)

CONTENT = "The EdgeFace-S model reaches 99.73% accuracy on LFW with 3.65 million parameters."


class StrictLLM:
    """Gateway'in gerçek imzası (agents/base.py LLMClient): sadece anahtar kelimeliler."""

    def __init__(self, output: CriticOutput | None = None, fail: Exception | None = None) -> None:
        self.output = output or CriticOutput()
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self,
        *,
        role: str,
        system: str,
        prompt: str,
        schema: type[Any] | None = None,
        cache_system: bool = False,
    ) -> Any:
        self.calls.append(
            {"role": role, "prompt": prompt, "schema": schema, "cache_system": cache_system}
        )
        if self.fail is not None:
            raise self.fail
        return self.output


class FakeCtx:
    def __init__(self, llm: StrictLLM) -> None:
        self.llm = llm


def make_state(
    findings: list[Finding] | None = None,
    table: ComparisonTable | None = None,
    quote: str = "reaches 99.73% accuracy on LFW",
    content: str = CONTENT,
    **extra: Any,
) -> dict[str, Any]:
    analysis = Analysis(
        findings=findings
        if findings is not None
        else [Finding(text="EdgeFace-S reaches 99.73% on LFW", evidence_ids=["e1"])],
        table=table,
        unknowns=["IJB-C result not found"],
    )
    return {
        "question": "EdgeFace accuracy?",
        "params": ResearchParams(lang="en"),
        "plan": None,
        "analysis": analysis,
        "evidence": [Evidence(id="e1", source_id="s1", sub_question_id="q1", quote=quote)],
        "sources": [Source(id="s1", url="https://a.example", title="A", content=content)],
        "critic_rounds": 0,
        "critique": None,
        **extra,
    }


async def run(state: dict[str, Any], llm: StrictLLM) -> Critique:
    result = await CriticAgent().run(state, FakeCtx(llm))  # type: ignore[arg-type]
    critique = result["critique"]
    assert isinstance(critique, Critique)
    return critique


def test_missing_numbers_ignores_single_digits_and_format_differences() -> None:
    assert missing_numbers("99.73% on LFW", ["accuracy of 99.730 %"]) == []
    assert missing_numbers("1,200 images and 2 models", ["1200 images"]) == []
    assert missing_numbers("accuracy 98.10%", ["accuracy 99.73%"]) == ["98.10"]


def test_decide_prefers_new_evidence_then_reanalysis() -> None:
    assert decide(["x"], ["gap"], ["q"], None) == CritiqueVerdict.NEED_EVIDENCE
    assert decide(["x"], [], [], None) == CritiqueVerdict.REANALYZE
    assert decide([], [], [], None) == CritiqueVerdict.APPROVE


def test_decide_does_not_repeat_the_same_search() -> None:
    previous = Critique(round=1, verdict=CritiqueVerdict.NEED_EVIDENCE, followup_queries=["q"])
    assert decide([], ["gap"], ["q"], previous) == CritiqueVerdict.APPROVE
    assert decide(["x"], ["gap"], ["q"], previous) == CritiqueVerdict.REANALYZE


@pytest.mark.asyncio
async def test_clean_analysis_is_approved() -> None:
    critique = await run(make_state(), StrictLLM())
    assert critique.verdict == CritiqueVerdict.APPROVE
    assert critique.round == 1


@pytest.mark.asyncio
async def test_llm_call_uses_gateway_contract_and_wraps_quotes_as_data() -> None:
    llm = StrictLLM()
    await run(make_state(), llm)
    call = llm.calls[0]
    assert call["role"] == "critic"
    assert call["schema"] is CriticOutput
    assert call["cache_system"] is True
    assert '<evidence id="e1">' in call["prompt"]


@pytest.mark.asyncio
async def test_number_not_in_evidence_triggers_reanalysis() -> None:
    wrong = Finding(text="EdgeFace-S reaches 98.10% on LFW", evidence_ids=["e1"])
    state = make_state(findings=[wrong])
    critique = await run(state, StrictLLM())
    assert critique.verdict == CritiqueVerdict.REANALYZE
    assert "98.10" in critique.unsupported_claims[0]


@pytest.mark.asyncio
async def test_claim_without_evidence_is_unsupported() -> None:
    state = make_state(findings=[Finding(text="EdgeFace is fast", evidence_ids=[])])
    critique = await run(state, StrictLLM())
    assert critique.verdict == CritiqueVerdict.REANALYZE
    assert "no evidence" in critique.unsupported_claims[0]


@pytest.mark.asyncio
async def test_quote_missing_from_source_is_unsupported() -> None:
    state = make_state(quote="a sentence that the source never contains at all")
    llm = StrictLLM()
    critique = await run(state, llm)
    assert critique.verdict == CritiqueVerdict.REANALYZE
    assert "not found in its source" in critique.unsupported_claims[0]
    assert llm.calls == []  # LLM'e gidecek doğrulanmış kanıt yok


@pytest.mark.asyncio
async def test_unverifiable_source_does_not_count_as_fabricated() -> None:
    critique = await run(make_state(content=""), StrictLLM())
    assert critique.verdict == CritiqueVerdict.APPROVE


@pytest.mark.asyncio
async def test_llm_unsupported_check_triggers_reanalysis() -> None:
    out = CriticOutput(checks=[ClaimCheck(claim_id="f1", verdict="unsupported", reason="differs")])
    critique = await run(make_state(), StrictLLM(out))
    assert critique.verdict == CritiqueVerdict.REANALYZE
    assert "differs" in critique.unsupported_claims[0]


@pytest.mark.asyncio
async def test_unknown_claim_id_from_llm_is_ignored() -> None:
    out = CriticOutput(checks=[ClaimCheck(claim_id="f99", verdict="unsupported")])
    critique = await run(make_state(), StrictLLM(out))
    assert critique.verdict == CritiqueVerdict.APPROVE


@pytest.mark.asyncio
async def test_gaps_with_queries_need_evidence() -> None:
    out = CriticOutput(gaps=["IJB-C accuracy"], followup_queries=["EdgeFace IJB-C accuracy"])
    critique = await run(make_state(), StrictLLM(out))
    assert critique.verdict == CritiqueVerdict.NEED_EVIDENCE
    assert critique.followup_queries == ["EdgeFace IJB-C accuracy"]


@pytest.mark.asyncio
async def test_same_followups_as_last_round_are_not_searched_again() -> None:
    out = CriticOutput(gaps=["IJB-C accuracy"], followup_queries=["EdgeFace IJB-C accuracy"])
    previous = Critique(
        round=1, verdict=CritiqueVerdict.NEED_EVIDENCE, followup_queries=["EdgeFace IJB-C accuracy"]
    )
    state = make_state(critic_rounds=1, critique=previous)
    critique = await run(state, StrictLLM(out))
    assert critique.verdict == CritiqueVerdict.APPROVE
    assert critique.round == 2
    assert critique.followup_queries == []


@pytest.mark.asyncio
async def test_table_cell_number_is_checked_against_cell_evidence() -> None:
    table = ComparisonTable(
        columns=["Metric", "EdgeFace"],
        rows=[["LFW", "97.00%"]],
        row_citations=[["e1"]],
        cell_citations=[[[], ["e1"]]],
    )
    small = Finding(text="EdgeFace is small", evidence_ids=["e1"])
    state = make_state(findings=[small], table=table)
    critique = await run(state, StrictLLM())
    assert critique.verdict == CritiqueVerdict.REANALYZE
    assert "97.00" in critique.unsupported_claims[0]


@pytest.mark.asyncio
async def test_llm_failure_falls_back_to_code_checks() -> None:
    critique = await run(make_state(), StrictLLM(fail=RuntimeError("down")))
    assert critique.verdict == CritiqueVerdict.APPROVE


@pytest.mark.asyncio
async def test_budget_error_is_not_swallowed() -> None:
    with pytest.raises(BudgetExceededError):
        await run(make_state(), StrictLLM(fail=BudgetExceededError(1.0, 1.0)))


@pytest.mark.asyncio
async def test_no_analysis_is_approved_without_llm_call() -> None:
    state = make_state()
    state["analysis"] = None
    llm = StrictLLM()
    critique = await run(state, llm)
    assert critique.verdict == CritiqueVerdict.APPROVE
    assert llm.calls == []


@pytest.mark.parametrize(
    ("claim", "quote"),
    [
        ("Sistem 10.000 istek işler", "handles 10,000 requests"),
        ("Bellek 1.200 MB", "uses 1200 MB"),
        ("Eşik 3,141 olarak seçildi", "a threshold of 3.141"),
    ],
)
def test_turkish_number_writing_is_not_reported_missing(claim: str, quote: str) -> None:
    assert missing_numbers(claim, [quote]) == []


def test_grouped_number_that_differs_is_still_reported() -> None:
    assert missing_numbers("Sistem 10.000 istek işler", ["handles 1,000 requests"]) == ["10.000"]
