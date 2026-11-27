import pytest
from pydantic import BaseModel

from app.llm import BudgetExceededError, FakeLLM, LLMGateway, LLMProviderError, load_config
from app.llm.gateway import ProviderResponse
from app.llm.pricing import compute_cost


class Out(BaseModel):
    answer: str


class ScriptedProvider:
    def __init__(self, script):  # list of ProviderResponse | Exception
        self.script = list(script)
        self.models: list[str] = []

    async def generate(self, *, model, **kwargs):
        self.models.append(model)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


async def _nosleep(_: float) -> None:
    return None


def gw(provider, **kw):
    return LLMGateway(provider, sleep=_nosleep, **kw)


def test_config_maps_all_roles() -> None:
    roles = load_config()["roles"]
    assert {"planner", "searcher", "reader", "analyst", "critic", "writer"} <= set(roles)


def test_cost_computation() -> None:
    assert compute_cost("claude-sonnet-5-5", 1_000_000, 1_000_000) == pytest.approx(18.0)
    assert compute_cost("fake", 10, 10) == 0


async def test_structured_output_and_ledger() -> None:
    p = ScriptedProvider([ProviderResponse('```json\n{"answer": "hi"}\n```', 100, 50)])
    g = gw(p)
    out = await g.complete(role="planner", system="s", prompt="p", schema=Out)
    assert out == Out(answer="hi")
    assert g.ledger.total_tokens == 150 and g.ledger.total_usd > 0
    assert g.ledger.entries[0].role == "planner"


async def test_retry_then_success() -> None:
    p = ScriptedProvider([LLMProviderError("boom"), ProviderResponse("ok", 1, 1)])
    assert await gw(p).complete(role="reader", system="s", prompt="p") == "ok"
    assert len(p.models) == 2 and len(set(p.models)) == 1


async def test_fallback_model_after_exhausted_retries() -> None:
    p = ScriptedProvider([LLMProviderError("x")] * 3 + [ProviderResponse("ok", 1, 1)])
    assert await gw(p).complete(role="planner", system="s", prompt="p") == "ok"
    assert p.models[-1] == "claude-opus-5-5" and p.models[0] == "claude-sonnet-5-5"


async def test_invalid_json_retries_then_fails() -> None:
    p = ScriptedProvider([ProviderResponse("not json", 1, 1)] * 6)
    with pytest.raises(LLMProviderError):
        await gw(p).complete(role="planner", system="s", prompt="p", schema=Out)


async def test_budget_enforced() -> None:
    p = ScriptedProvider([ProviderResponse("ok", 1_000_000, 0)] * 2)
    g = gw(p, budget_usd=0.5)
    await g.complete(role="planner", system="s", prompt="p")
    assert g.budget_fraction >= 1.0
    with pytest.raises(BudgetExceededError):
        await g.complete(role="planner", system="s", prompt="p")


async def test_unknown_role() -> None:
    with pytest.raises(KeyError):
        await gw(ScriptedProvider([])).complete(role="nope", system="s", prompt="p")


async def test_fake_llm() -> None:
    f = FakeLLM({"planner": [{"answer": "a"}, {"answer": "b"}], "writer": lambda p: f"echo:{p}"})
    assert (await f.complete(role="planner", system="", prompt="", schema=Out)).answer == "a"
    assert (await f.complete(role="planner", system="", prompt="", schema=Out)).answer == "b"
    assert (await f.complete(role="planner", system="", prompt="", schema=Out)).answer == "b"
    assert await f.complete(role="writer", system="", prompt="x") == "echo:x"
    assert len(f.calls) == 4
    with pytest.raises(KeyError):
        await f.complete(role="critic", system="", prompt="")
