"""LLM gateway: role -> model routing, retry/backoff, fallback, structured output, cost ledger."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from app.llm.pricing import compute_cost
from app.llm.usage import record_usage
from app.orchestrator.contracts import CostEntry, CostLedger

T = TypeVar("T", bound=BaseModel)
DEFAULT_CONFIG = Path(__file__).with_name("models.yaml")


class LLMProviderError(Exception):
    """Raised by providers for failures that may succeed on retry/fallback.

    ``retryable=False`` (bad key, bad request, unknown model) skips the remaining
    attempts on that model; the fallback model is still tried.
    """

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


# Repeating the same request cannot fix these; 408, 409, 429 and 5xx can pass next time.
_PERMANENT_STATUS = frozenset({400, 401, 403, 404, 413, 422})


class BudgetExceededError(Exception):
    def __init__(self, spent: float, budget: float) -> None:
        super().__init__(f"budget exceeded: ${spent:.4f} >= ${budget:.4f}")
        self.spent = spent
        self.budget = budget


@dataclass
class ProviderResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0


class Provider(Protocol):
    async def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None,
        cache_system: bool,
        timeout_s: float,
    ) -> ProviderResponse: ...


class LiteLLMProvider:
    """Real provider via LiteLLM (provider swap = config change). Imported lazily."""

    async def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None,
        cache_system: bool,
        timeout_s: float,
    ) -> ProviderResponse:
        import litellm  # type: ignore[import-not-found,unused-ignore]

        sys_msg: dict[str, Any] = {"role": "system", "content": system}
        if cache_system:
            sys_msg["content"] = [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ]
        if json_schema is not None:
            prompt = f"{prompt}\n\nRespond ONLY with JSON matching this schema:\n{json.dumps(json_schema)}"
        try:
            resp = await litellm.acompletion(
                model=model,
                messages=[sys_msg, {"role": "user", "content": prompt}],
                timeout=timeout_s,
                # The gateway owns retries; hidden ones would multiply the attempts.
                num_retries=0,
                max_retries=0,
            )
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            raise LLMProviderError(str(exc), retryable=status not in _PERMANENT_STATUS) from exc
        usage = resp.usage
        return ProviderResponse(
            text=resp.choices[0].message.content or "",
            input_tokens=getattr(usage, "prompt_tokens", 0),
            output_tokens=getattr(usage, "completion_tokens", 0),
            # prompt_tokens includes cache reads, which are billed at the cheaper rate.
            cached_input_tokens=getattr(
                getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0
            )
            or 0,
        )


def load_config(path: Path | None = None, *, profile: str | None = None) -> dict[str, Any]:
    """Read models.yaml; a profile (argument or LLM_PROFILE) overrides its role mapping."""
    with (path or DEFAULT_CONFIG).open(encoding="utf-8") as fh:
        data: dict[str, Any] = yaml.safe_load(fh)
    profile = profile or os.getenv("LLM_PROFILE", "").strip()
    if profile:
        profiles = data.get("profiles", {})
        if profile not in profiles:
            # A typo must not silently run (and bill) the expensive default models.
            raise ValueError(f"unknown LLM profile '{profile}' (known: {', '.join(profiles)})")
        data["roles"] = {**data["roles"], **profiles[profile]}
    return data


def _capped(budget_usd: float | None) -> float | None:
    """LLM_MAX_BUDGET_USD limits every job on this machine, whatever the request asked for."""
    cap = os.getenv("LLM_MAX_BUDGET_USD", "").strip()
    if not cap:
        return budget_usd
    return float(cap) if budget_usd is None else min(budget_usd, float(cap))


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _parse_json(text: str) -> Any:
    return json.loads(_FENCE.sub("", text.strip()))


class LLMGateway:
    """One gateway per job: it owns that job's CostLedger and enforces its budget."""

    def __init__(
        self,
        provider: Provider,
        *,
        config: dict[str, Any] | None = None,
        budget_usd: float | None = None,
        on_cost: Callable[[CostEntry], Awaitable[None]] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.provider = provider
        self.config = config or load_config()
        self.budget_usd = _capped(budget_usd)
        self.ledger = CostLedger()
        self._on_cost = on_cost
        self._sleep = sleep

    # -- budget helpers (graph uses these for the 90% / 100% rules) -------------
    @property
    def budget_fraction(self) -> float:
        if not self.budget_usd:
            return 0.0
        return self.ledger.total_usd / self.budget_usd

    def model_for(self, role: str) -> tuple[str, str | None]:
        try:
            cfg = self.config["roles"][role]
        except KeyError:
            raise KeyError(f"unknown LLM role '{role}'") from None
        return cfg["model"], cfg.get("fallback")

    async def complete(
        self,
        *,
        role: str,
        system: str,
        prompt: str,
        schema: type[T] | None = None,
        cache_system: bool = False,
    ) -> Any:
        if self.budget_usd is not None and self.ledger.total_usd >= self.budget_usd:
            raise BudgetExceededError(self.ledger.total_usd, self.budget_usd)
        primary, fallback = self.model_for(role)
        models = [primary] + ([fallback] if fallback else [])
        json_schema = schema.model_json_schema() if schema else None
        last_exc: Exception | None = None
        for model in models:
            try:
                return await self._call_with_retry(
                    role, model, system, prompt, schema, json_schema, cache_system
                )
            except LLMProviderError as exc:
                last_exc = exc
        raise LLMProviderError(f"all models failed for role '{role}': {last_exc}")

    async def _call_with_retry(
        self,
        role: str,
        model: str,
        system: str,
        prompt: str,
        schema: type[T] | None,
        json_schema: dict[str, Any] | None,
        cache_system: bool,
    ) -> Any:
        retry = self.config.get("retry", {})
        attempts = int(retry.get("max_attempts", 3))
        base = float(retry.get("base_delay_s", 0.5))
        cap = float(retry.get("max_delay_s", 8.0))
        timeouts = self.config.get("role_timeout_s", {})
        timeout = float(timeouts.get(role, self.config.get("timeout_s", 120)))
        for attempt in range(1, attempts + 1):
            try:
                resp = await self.provider.generate(
                    model=model,
                    system=system,
                    prompt=prompt,
                    json_schema=json_schema,
                    cache_system=cache_system,
                    timeout_s=timeout,
                )
                await self._record(role, model, resp)
                if schema is None:
                    return resp.text
                return schema.model_validate(_parse_json(resp.text))
            except (LLMProviderError, ValidationError, json.JSONDecodeError) as exc:
                if attempt == attempts or not getattr(exc, "retryable", True):
                    if isinstance(exc, LLMProviderError):
                        raise
                    raise LLMProviderError(f"invalid structured output: {exc}") from exc
                await self._sleep(min(base * 2 ** (attempt - 1), cap))
        raise AssertionError("unreachable")

    async def _record(self, role: str, model: str, resp: ProviderResponse) -> None:
        entry = CostEntry(
            role=role,
            model=model,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cost_usd=compute_cost(
                model, resp.input_tokens, resp.output_tokens, resp.cached_input_tokens
            ),
        )
        self.ledger = self.ledger.add(entry)
        record_usage(entry)
        if self._on_cost:
            await self._on_cost(entry)
