"""Model prices and cost from measured usage.

Cost = uncached input x input price + cache reads x cache price + output x output price.
Always computed from the model's own `usage`, never from another model's numbers.
"""

from __future__ import annotations

from dataclasses import dataclass

from faa.llm.types import Usage


@dataclass(frozen=True)
class ModelPricing:
    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float | None = None  # None: cache reads billed as input

    def cost(self, usage: Usage) -> float:
        """USD for one call. Cache writes are charged at the input price, which slightly
        under-counts Anthropic's cache-write premium."""
        cache_price = self.cache_read_per_mtok
        if cache_price is None:
            cache_price = self.input_per_mtok
        return (
            (usage.input_tokens + usage.cache_creation_input_tokens) * self.input_per_mtok
            + usage.cache_read_input_tokens * cache_price
            + usage.output_tokens * self.output_per_mtok
        ) / 1_000_000


# USD per million tokens, for providers without a live price list. Prime is live.
STATIC_PRICES: dict[str, ModelPricing] = {
    "anthropic:claude-opus-5-5": ModelPricing(4.0, 20.0, 0.20),
    "anthropic:claude-sonnet-5-5": ModelPricing(2.0, 10.0, 0.10),
    "anthropic:claude-haiku-5-5": ModelPricing(0.10, 0.50),
}
