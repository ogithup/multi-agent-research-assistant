from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from app.agents.writer.followup import (
    NO_CITATION_NOTE,
    NOT_FOUND,
    FollowupAnswerer,
    FollowupOutput,
    strip_unknown_citations,
    unverified_numbers,
)
from app.llm.gateway import BudgetExceededError


@dataclass
class P:
    n: int
    text: str
    location: str = ""


class _Ledger:
    total_usd = 0.002


class FakeLLM:
    """Mirrors the gateway: keyword-only ``complete``."""

    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.calls: list[dict[str, Any]] = []
        self.ledger = _Ledger()

    async def complete(
        self,
        *,
        role: str,
        system: str,
        prompt: str,
        schema: type[FollowupOutput] | None = None,
        cache_system: bool = False,
    ) -> FollowupOutput:
        self.calls.append({"role": role, "prompt": prompt})
        if isinstance(self.reply, Exception):
            raise self.reply
        return FollowupOutput(answer_markdown=self.reply)


PASSAGES = [
    P(1, "EdgeFace-S has 3.65 million parameters and reaches 99.78% on LFW.", "page 2"),
    P(2, "GhostFaceNetV1 reaches 99.73% on LFW."),
]


async def _ask(reply: str | Exception, passages: list[P] | None = None) -> tuple[str, float]:
    llm = FakeLLM(reply)
    return await FollowupAnswerer(lambda: llm).answer(
        report_question="face models",
        question="LFW?",
        passages=PASSAGES if passages is None else passages,
    )


async def test_no_passages_means_no_model_call() -> None:
    llm = FakeLLM("never used")
    text, cost = await FollowupAnswerer(lambda: llm).answer(
        report_question="t", question="q", passages=[]
    )
    assert text == NOT_FOUND and cost == 0.0 and llm.calls == []


async def test_good_answer_passes_unchanged_and_reports_cost() -> None:
    text, cost = await _ask("EdgeFace-S reaches 99.78% on LFW [1].")
    assert text == "EdgeFace-S reaches 99.78% on LFW [1]."
    assert cost == 0.002


async def test_prompt_contains_numbered_passages_and_role_is_writer() -> None:
    llm = FakeLLM("ok [1].")
    await FollowupAnswerer(lambda: llm).answer(report_question="t", question="q", passages=PASSAGES)
    assert llm.calls[0]["role"] == "writer"
    assert "[1] (page 2) EdgeFace-S" in llm.calls[0]["prompt"]


async def test_unknown_citation_is_removed() -> None:
    text, _ = await _ask("EdgeFace-S reaches 99.78% on LFW [1] [7].")
    assert "[7]" not in text and "[1]" in text


async def test_answer_without_valid_citation_is_flagged() -> None:
    text, _ = await _ask("It is very accurate [9].")
    assert text.endswith(NO_CITATION_NOTE.strip()) and "[9]" not in text


async def test_invented_number_is_flagged() -> None:
    text, _ = await _ask("EdgeFace-S reaches 99.99% on LFW [1].")
    assert "99.99" in text.split("> Not:")[1]


async def test_number_from_other_uncited_passage_is_flagged() -> None:
    text, _ = await _ask("EdgeFace-S reaches 99.73% on LFW [1].")
    assert "99.73" in text.split("> Not:")[1]


async def test_budget_error_is_not_swallowed() -> None:
    with pytest.raises(BudgetExceededError):
        await _ask(BudgetExceededError(1.0, 0.25))


def test_strip_unknown_citations_keeps_order_and_dedupes() -> None:
    assert strip_unknown_citations("a [2] b [1] c [2] d [5].", {1, 2}) == (
        "a [2] b [1] c [2] d.",
        [2, 1],
    )


def test_unverified_numbers_ignores_single_digits_and_commas() -> None:
    ps = [P(1, "3.65 million params")]
    assert unverified_numbers("3,65 million and 2 models [1]", ps, [1]) == []


def test_grouped_citations_are_split_and_accepted() -> None:
    passages = [P(1, "a"), P(2, "b")]
    assert FollowupAnswerer.check("Hızlıdır [1, 2].", passages) == "Hızlıdır [1][2]."
