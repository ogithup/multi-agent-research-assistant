import sys
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.llm import BudgetExceededError, FakeLLM, LLMGateway, LLMProviderError, load_config
from app.llm.gateway import LiteLLMProvider, ProviderResponse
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


async def test_permanent_error_skips_retries_but_tries_the_fallback() -> None:
    p = ScriptedProvider(
        [LLMProviderError("bad request", retryable=False), ProviderResponse("ok", 1, 1)]
    )
    assert await gw(p).complete(role="planner", system="s", prompt="p") == "ok"
    assert p.models == ["claude-sonnet-5-5", "claude-opus-5-5"]


async def test_each_role_has_its_own_call_timeout() -> None:
    seen: list[float] = []

    class Recording:
        async def generate(self, *, timeout_s, **kwargs):
            seen.append(timeout_s)
            return ProviderResponse("ok", 1, 1)

    gateway = gw(Recording())
    await gateway.complete(role="searcher", system="s", prompt="p")
    await gateway.complete(role="analyst", system="s", prompt="p")
    assert seen == [30, 90]


def _fake_litellm(monkeypatch, acompletion) -> None:
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=acompletion))


async def _generate():
    return await LiteLLMProvider().generate(
        model="m", system="s", prompt="p", json_schema=None, cache_system=False, timeout_s=5
    )


@pytest.mark.parametrize(("status", "retryable"), [(401, False), (429, True), (None, True)])
async def test_provider_marks_permanent_errors(monkeypatch, status, retryable) -> None:
    async def acompletion(**kwargs):
        assert kwargs["num_retries"] == kwargs["max_retries"] == 0
        error = RuntimeError("boom")
        error.status_code = status
        raise error

    _fake_litellm(monkeypatch, acompletion)
    with pytest.raises(LLMProviderError) as caught:
        await _generate()
    assert caught.value.retryable is retryable


async def test_provider_reports_cached_input_tokens(monkeypatch) -> None:
    async def acompletion(**kwargs):
        usage = SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=7,
            prompt_tokens_details=SimpleNamespace(cached_tokens=80),
        )
        message = SimpleNamespace(content="ok")
        return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=message)])

    _fake_litellm(monkeypatch, acompletion)
    response = await _generate()
    assert (response.input_tokens, response.cached_input_tokens) == (100, 80)
