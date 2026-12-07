"""Budget guard (S3-OG-2): real agents, a real gateway and a provider that costs money."""

import json
from typing import Any

import pytest

from app.agents.base import AgentContext
from app.llm.gateway import LLMGateway, ProviderResponse, load_config
from app.orchestrator import registry
from app.orchestrator.budget import partial_report
from app.orchestrator.contracts import (
    AgentEvent,
    Critique,
    CritiqueVerdict,
    Evidence,
    ResearchParams,
    Source,
    SourceType,
)
from app.orchestrator.graph import GraphConfig, ResearchJob, run_research
from app.orchestrator.state import initial_state

PLAN = {
    "sub_questions": [
        {"text": f"EdgeFace topic {name}", "queries": [name]} for name in ("alpha", "beta", "gamma")
    ]
}


class Provider:
    """Every call costs $0.003 on the sonnet price list and $0.001 on haiku."""

    def __init__(self) -> None:
        self.models: list[str] = []

    async def generate(self, *, model: str, system: str, **kw: Any) -> ProviderResponse:
        self.models.append(model)
        schema = (kw["json_schema"] or {}).get("title")
        if schema == "_PlanDraft":
            text = json.dumps(PLAN)
        elif schema == "_Queries":
            text = json.dumps({"queries": ["x"]})
        else:
            text = "Rapor [1]"
        return ProviderResponse(text=text, input_tokens=1000)


class Tool:
    def __init__(self, fn: Any) -> None:
        self.fn = fn

    async def run(self, **kw: Any) -> Any:
        return self.fn(**kw)


class Tools:
    def get(self, name: str) -> Any:
        if name == "web_search":
            return Tool(
                lambda query, max_results: [
                    {"url": f"https://{query}.org/p", "title": query, "score": 0.9}
                ]
            )
        return Tool(lambda url: {"text": f"EdgeFace topic alpha beta gamma results from {url}."})


async def _run(budget: float, config: GraphConfig | None = None) -> tuple[Any, Any, Provider]:
    events: list[AgentEvent] = []

    async def emit(event: AgentEvent) -> None:
        events.append(event)

    provider = Provider()
    ctx = AgentContext(llm=LLMGateway(provider, budget_usd=budget), tools=Tools(), emit=emit)
    params = ResearchParams(source_types=[SourceType.WEB], max_budget_usd=budget)
    job = ResearchJob("j1", "u1", "EdgeFace?", params)
    return await run_research(job, ctx, config=config), events, provider


async def test_spent_budget_still_ends_in_a_sourced_partial_report() -> None:
    # The planner alone spends the whole budget.
    final, events, provider = await _run(0.002)
    assert len(provider.models) == 1
    report = final["report"]
    assert report.partial and "Bütçe sınırına ulaşıldı" in report.markdown
    assert len(final["sources"]) == 3 and report.citations
    assert "https://alpha.org/p" in report.markdown
    assert events[-1].type == "completed" and events[-1].data["partial"] is True


async def test_enough_budget_gives_a_normal_report() -> None:
    final, _, _ = await _run(5.0)
    assert not final["report"].partial and "Rapor [1]" in final["report"].markdown


@pytest.mark.parametrize(("budget", "reviews"), [(5.0, 1), (0.0131, 0)])
async def test_critic_is_skipped_from_ninety_percent(
    monkeypatch: pytest.MonkeyPatch, budget: float, reviews: int
) -> None:
    ran: list[str] = []

    class Critic:
        async def run(self, state: Any, ctx: Any) -> dict[str, Any]:
            ran.append("critic")
            return {"critique": Critique(round=1, verdict=CritiqueVerdict.APPROVE)}

    monkeypatch.setitem(registry._AGENTS, "critic", Critic)
    # Planner + 3 searchers = $0.012, i.e. 92 % of the small budget.
    await _run(budget, GraphConfig(critic_enabled=True))
    assert len(ran) == reviews


def test_partial_report_keeps_web_text_inert() -> None:
    state = initial_state(job_id="j", user_id="u", question="q")
    state["sources"] = [Source(id="s1", url="https://a.org", title="![x](http://evil) <b>")]
    state["evidence"] = [
        Evidence(id="e1", source_id="s1", sub_question_id="q1", quote="see [7]\n![p](http://e/p)")
    ]
    markdown = partial_report(state).markdown
    assert "![x]" not in markdown and "![p]" not in markdown and "<b>" not in markdown
    assert "[7]" not in markdown and "[1]" in markdown


def test_partial_report_without_evidence_says_so() -> None:
    report = partial_report(initial_state(job_id="j", user_id="u", question="q"))
    assert report.partial and report.citations == [] and "kanıt toplanamadı" in report.markdown


def test_haiku_profile_moves_every_role(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROFILE", "haiku")
    roles = load_config()["roles"]
    assert {r["model"] for r in roles.values()} == {"claude-haiku-5-5"}
    assert all("fallback" not in r for r in roles.values())
    monkeypatch.delenv("LLM_PROFILE")
    assert load_config()["roles"]["writer"]["model"] == "claude-sonnet-5-5"
    with pytest.raises(ValueError, match="unknown LLM profile"):
        load_config(profile="hiaku")


@pytest.mark.parametrize(
    ("cap", "asked", "expected"),
    [("", 1.0, 1.0), ("0.25", 1.0, 0.25), ("0.25", 0.1, 0.1), ("0.25", None, 0.25)],
)
def test_budget_cap_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, cap: str, asked: float | None, expected: float
) -> None:
    monkeypatch.setenv("LLM_MAX_BUDGET_USD", cap)
    assert LLMGateway(Provider(), budget_usd=asked).budget_usd == expected
