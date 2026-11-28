"""Model prices and cost from measured usage.

Cost = input tokens x input price + output tokens x output price (+ cache reads).
Always compute from the model's own `usage`, never from another model's numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from faa.llm.types import Usage


@dataclass(frozen=True)
class ModelPricing:
    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float | None = None

    def cost(self, usage: Usage) -> float:
        """USD for one call. Adapters normalise `usage.input_tokens` to *uncached* input.

        Cache reads use the cache price (input price if unknown). Cache writes are
        charged at the input price, which slightly under-counts Anthropic's write premium.
        """
        cache_price = (
            self.cache_read_per_mtok
            if self.cache_read_per_mtok is not None
            else self.input_per_mtok
        )
        return (
            (usage.input_tokens + usage.cache_creation_input_tokens) * self.input_per_mtok
            + usage.cache_read_input_tokens * cache_price
            + usage.output_tokens * self.output_per_mtok
        ) / 1_000_000


# Static first-party prices (USD per million tokens) for providers without a live
# price endpoint. Keep in sync with provider pricing pages; Prime prices are live.
STATIC_PRICES: dict[str, ModelPricing] = {
    "anthropic:claude-opus-5-5": ModelPricing(4.0, 20.0, 0.20),
    "anthropic:claude-sonnet-5-5": ModelPricing(2.0, 10.0, 0.10),
    "anthropic:claude-haiku-5-5": ModelPricing(0.10, 0.50),
}


@dataclass(frozen=True)
class CatalogModel:
    """One row of an OpenAI-compatible `/models` listing (Prime's includes prices)."""

    id: str
    serving: str | None  # Prime: "hosted" (served by Prime) or "gateway" (may be unserved)
    pricing: ModelPricing | None
    context_window: int | None
    supports_tools: bool
    supports_json: bool
    supports_reasoning: bool | None
    output_modalities: tuple[str, ...]


def parse_catalog(payload: dict[str, Any]) -> list[CatalogModel]:
    """Parse a `/models` response (pure). Tolerates `.data[]` or `.models[]`."""
    rows = payload.get("data") or payload.get("models") or []
    out: list[CatalogModel] = []
    for m in rows:
        p = m.get("pricing") or {}
        specs = m.get("specs") or {}
        params = set(m.get("supported_parameters") or [])
        pricing = None
        if p.get("input_usd_per_mtok") is not None and p.get("output_usd_per_mtok") is not None:
            pricing = ModelPricing(
                float(p["input_usd_per_mtok"]),
                float(p["output_usd_per_mtok"]),
                float(p["cache_read_usd_per_mtok"])
                if p.get("cache_read_usd_per_mtok") is not None
                else None,
            )
        out.append(
            CatalogModel(
                id=str(m["id"]),
                serving=m.get("serving"),
                pricing=pricing,
                context_window=m.get("context_window") or m.get("context_length"),
                supports_tools="tools" in params,
                supports_json=bool(params & {"response_format", "structured_outputs"}),
                supports_reasoning=specs.get("supports_reasoning"),
                output_modalities=tuple((specs.get("modalities") or {}).get("output") or ()),
            )
        )
    return out
