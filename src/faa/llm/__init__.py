"""Provider-agnostic LLM wrapper.

Pick a model with a spec string `"<provider>:<model id>"` (FAA_LLM_MODEL), e.g.
`prime:openai/gpt-oss-120b`, `anthropic:claude-opus-5-5`, `openai:gpt-5-mini`.
Keys come from the environment only (see `.env.example`).
"""

from __future__ import annotations

from typing import Any

from faa.config import Settings, get_settings
from faa.llm.base import LLMClient
from faa.llm.pricing import STATIC_PRICES, ModelPricing
from faa.llm.providers import ModelSpec, parse_model_spec
from faa.llm.types import (
    BudgetExceededError,
    GenerationDefaults,
    LLMError,
    LLMProviderError,
    LLMResponse,
    Message,
    TextPart,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
)

__all__ = [
    "BudgetExceededError",
    "GenerationDefaults",
    "LLMClient",
    "LLMError",
    "LLMProviderError",
    "LLMResponse",
    "Message",
    "ModelSpec",
    "TextPart",
    "ToolCall",
    "ToolResult",
    "ToolSpec",
    "Usage",
    "get_llm_client",
    "parse_model_spec",
    "resolve_pricing",
]


def _secret(settings: Settings, attr: str) -> str | None:
    value: Any = getattr(settings, attr, None)
    if value is None:
        return None
    return str(value.get_secret_value()) if hasattr(value, "get_secret_value") else str(value)


def resolve_pricing(spec: ModelSpec, settings: Settings | None = None) -> ModelPricing | None:
    """Static price table first, then the provider's live catalogue (Prime)."""
    if str(spec) in STATIC_PRICES:
        return STATIC_PRICES[str(spec)]
    if spec.config.live_pricing:
        from faa.llm.catalog import fetch_catalog

        for m in fetch_catalog(spec.provider, settings):
            if m.id == spec.model:
                return m.pricing
    return None


def get_llm_client(
    spec: str | None = None,
    *,
    settings: Settings | None = None,
    for_evals: bool = False,
    pricing: ModelPricing | None = None,
) -> LLMClient:
    """Build a client from a model spec (defaults: FAA_LLM_MODEL / FAA_LLM_EVAL_MODEL)."""
    s = settings or get_settings()
    ms = parse_model_spec(spec or (s.llm_eval_model if for_evals else s.llm_model))
    cfg = ms.config
    defaults = GenerationDefaults(
        max_tokens=s.llm_max_tokens, temperature=s.llm_temperature, effort=s.llm_effort
    )
    api_key = _secret(s, cfg.api_key_setting)
    if pricing is None:
        pricing = resolve_pricing(ms, s) if api_key else STATIC_PRICES.get(str(ms))

    if cfg.kind == "anthropic":
        from faa.llm.anthropic_client import AnthropicClient

        return AnthropicClient(
            ms.model,
            api_key=api_key,
            pricing=pricing,
            defaults=defaults,
            max_retries=s.llm_max_retries,
            timeout_s=s.llm_timeout_s,
        )

    from faa.llm.openai_compat import OpenAICompatClient

    base_url = cfg.base_url or (_secret(s, cfg.base_url_setting) if cfg.base_url_setting else None)
    if not base_url:
        raise ValueError(f"Provider {ms.provider!r} needs a base URL ({cfg.base_url_setting})")
    if not api_key:
        env = cfg.api_key_setting.upper()
        raise ValueError(f"Provider {ms.provider!r} needs an API key: set {env} in .env")
    headers = (
        {"X-Prime-Team-ID": s.prime_team_id} if ms.provider == "prime" and s.prime_team_id else None
    )
    return OpenAICompatClient(
        provider=ms.provider,
        model=ms.model,
        base_url=base_url,
        api_key=api_key,
        pricing=pricing,
        defaults=defaults,
        max_tokens_param=cfg.max_tokens_param,
        supports_reasoning_effort=cfg.supports_reasoning_effort,
        default_headers=headers,
        max_retries=s.llm_max_retries,
        timeout_s=s.llm_timeout_s,
    )
