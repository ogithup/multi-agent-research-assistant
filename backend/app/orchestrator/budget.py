"""Budget guard (S3-OG-2, docs section 8.4, NFR-09). Owner: Oguz.

The gateway refuses new LLM calls once a job's budget is spent. The graph turns that
into a finished, clearly marked partial report instead of a failed job:

  90 %  the Critic loop is skipped
  100 % no further LLM calls; the writer reports what was already collected
"""

from __future__ import annotations

import re
from typing import Any

from app.agents.base import LLMClient
from app.llm.gateway import BudgetExceededError, LLMProviderError
from app.orchestrator.contracts import Citation, Report, Source
from app.orchestrator.state import ResearchState

SKIP_CRITIC_AT = 0.9
_QUOTES_PER_SOURCE = 3
_CITATION_LIKE = re.compile(r"\[\d+(?:\s*,\s*\d+)*\]")
_TEXT = {
    "tr": {
        "notice": "Bütçe sınırına ulaşıldı. Bu kısmi rapor, model yorumu olmadan o ana kadar "
        "toplanan kaynaklardan derlendi.",
        "evidence": "Toplanan kanıtlar",
        "none": "Bütçe dolmadan kanıt toplanamadı.",
        "refs": "Kaynakça",
    },
    "en": {
        "notice": "The budget limit was reached. This partial report lists what had been "
        "collected, without model interpretation.",
        "evidence": "Collected evidence",
        "none": "No evidence was collected before the budget ran out.",
        "refs": "References",
    },
}


def spent_fraction(llm: LLMClient) -> float:
    """Share of the job budget already spent; 0 for clients without a budget."""
    return float(getattr(llm, "budget_fraction", 0.0))


class BudgetSoftLLM:
    """For steps that can finish without the model.

    A refused call looks like a provider failure, so the agent takes its own fallback
    (searcher: planned queries only; reader: word matching; writer: no free text).
    """

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm
        self.exhausted = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._llm, name)  # ledger, budget_fraction, ...

    async def complete(self, **kwargs: Any) -> Any:
        try:
            return await self._llm.complete(**kwargs)
        except BudgetExceededError as exc:
            self.exhausted = True
            raise LLMProviderError(str(exc)) from exc


def _plain(text: str) -> str:
    """Quotes and titles are web content: keep them from becoming links, images or citations."""
    text = _CITATION_LIKE.sub("", " ".join(text.split()))
    return text.replace("[", "\\[").replace("]", "\\]").replace("<", "&lt;")


def partial_report(state: ResearchState) -> Report:
    """Report built without any LLM call, from the evidence already in the state."""
    text = _TEXT.get(state["params"].lang, _TEXT["tr"])
    readable = [s for s in state["sources"] if s.accessible]
    quoted: list[tuple[Source, list[str]]] = []
    for source in readable:
        best = sorted(
            (e for e in state["evidence"] if e.source_id == source.id), key=lambda e: -e.score
        )[:_QUOTES_PER_SOURCE]
        if best:
            quoted.append((source, [_plain(e.quote) for e in best]))

    lines = [f"# {state['question']}", "", f"> {text['notice']}", "", f"## {text['evidence']}"]
    for n, (_, quotes) in enumerate(quoted, 1):
        lines += [f"- “{quote}” [{n}]" for quote in quotes]
    if not quoted:
        lines.append(text["none"])
    else:
        lines += ["", f"## {text['refs']}"]
        lines += [f"[{n}] {_plain(s.title)} - {s.url}" for n, (s, _) in enumerate(quoted, 1)]
    return Report(
        markdown="\n".join(lines) + "\n",
        summary=text["notice"],
        citations=[Citation(n=n, source_id=s.id) for n, (s, _) in enumerate(quoted, 1)],
        inaccessible_sources=[s.url for s in state["sources"] if not s.accessible],
        partial=True,
    )
