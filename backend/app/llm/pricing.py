"""Token pricing (USD per 1M tokens). Values are estimates: verify against provider price list."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input_per_mtok: float
    output_per_mtok: float
    cached_input_per_mtok: float | None = None


PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(15.0, 75.0, 1.5),
    "claude-sonnet-5-5": Price(3.0, 15.0, 0.3),
    "claude-haiku-5-5": Price(1.0, 5.0, 0.1),
    "fake": Price(0.0, 0.0, 0.0),
}


def compute_cost(
    model: str, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0
) -> float:
    price = PRICES.get(model)
    if price is None:
        raise KeyError(f"no pricing for model '{model}'")
    cached_rate = price.cached_input_per_mtok
    if cached_rate is None:
        cached_rate = price.input_per_mtok
    fresh = max(input_tokens - cached_input_tokens, 0)
    return (
        fresh * price.input_per_mtok
        + cached_input_tokens * cached_rate
        + output_tokens * price.output_per_mtok
    ) / 1_000_000
