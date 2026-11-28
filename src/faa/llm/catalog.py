"""Live model catalogue (`GET /models`) and price lookup.

Prime's listing includes prices, serving status and capabilities per model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import openai

from faa.config import Settings
from faa.llm.pricing import STATIC_PRICES, ModelPricing
from faa.llm.providers import ModelSpec, require_endpoint
from faa.llm.types import LLMProviderError


@dataclass(frozen=True)
class CatalogModel:
    id: str
    serving: str | None  # Prime: "hosted" (served by Prime) or "gateway" (may be unserved)
    pricing: ModelPricing | None
    context_window: int | None
    supports_tools: bool
    supports_json: bool
    supports_reasoning: bool | None


def parse_catalog(items: list[dict[str, Any]]) -> list[CatalogModel]:
    """Parse `/models` items (pure)."""
    out = []
    for m in items:
        p = m.get("pricing") or {}
        params = set(m.get("supported_parameters") or [])
        pricing = None
        if p.get("input_usd_per_mtok") is not None and p.get("output_usd_per_mtok") is not None:
            cache = p.get("cache_read_usd_per_mtok")
            pricing = ModelPricing(
                float(p["input_usd_per_mtok"]),
                float(p["output_usd_per_mtok"]),
                None if cache is None else float(cache),
            )
        out.append(
            CatalogModel(
                id=str(m["id"]),
                serving=m.get("serving"),
                pricing=pricing,
                context_window=m.get("context_window") or m.get("context_length"),
                supports_tools="tools" in params,
                supports_json=bool(params & {"response_format", "structured_outputs"}),
                supports_reasoning=(m.get("specs") or {}).get("supports_reasoning"),
            )
        )
    return out


_CACHE: dict[str, list[CatalogModel]] = {}


def fetch_catalog(provider: str, settings: Settings) -> list[CatalogModel]:
    """The provider's model list, fetched once per process."""
    if provider not in _CACHE:
        ep = require_endpoint(provider, settings)
        client = openai.OpenAI(
            base_url=ep.base_url, api_key=ep.api_key, default_headers=ep.headers, timeout=30.0
        )
        try:
            # Provider-specific fields (pricing, serving, specs) survive in model_dump().
            items = [m.model_dump() for m in client.models.list()]
        except openai.APIStatusError as e:
            raise LLMProviderError(
                f"{provider} /models {e.status_code}", status_code=e.status_code
            ) from e
        except openai.APIConnectionError as e:
            raise LLMProviderError(f"{provider} /models: connection failed", retryable=True) from e
        _CACHE[provider] = parse_catalog(items)
    return _CACHE[provider]


def price_for(spec: ModelSpec, settings: Settings) -> ModelPricing | None:
    """Static price table first, then the provider's live catalogue, else unknown."""
    if str(spec) in STATIC_PRICES:
        return STATIC_PRICES[str(spec)]
    if not spec.config.live_pricing:
        return None
    models = fetch_catalog(spec.provider, settings)
    return next((m.pricing for m in models if m.id == spec.model), None)
