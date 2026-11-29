"""Provider-agnostic LLM layer.

Pick a model with a spec string `"<provider>:<model id>"` (FAA_LLM_MODEL), e.g.
`prime:openai/gpt-oss-120b`, `anthropic:claude-opus-5-5`, `openai:gpt-5-mini`.
Keys come from the environment only (see `.env.example` and docs/LLM_PROVIDERS.md).
"""

from __future__ import annotations

from faa.config import Settings, get_settings
from faa.llm.base import LLMClient
from faa.llm.pricing import ModelPricing
from faa.llm.providers import ModelSpec, parse_model_spec, require_endpoint, resolve_endpoint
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
    "get_app_llm_client",
    "get_llm_client",
    "parse_model_spec",
]


def get_llm_client(
    spec: str | None = None,
    *,
    settings: Settings | None = None,
    for_evals: bool = False,
    pricing: ModelPricing | None = None,
) -> LLMClient:
    """Build a client for a model spec (default: FAA_LLM_MODEL, or FAA_LLM_EVAL_MODEL).

    If `pricing` is not given it is looked up: the static table, or Prime's live
    catalogue (one network call per process).
    """
    from faa.llm.anthropic_client import AnthropicClient
    from faa.llm.catalog import price_for
    from faa.llm.openai_compat import OpenAICompatClient

    s = settings or get_settings()
    ms = parse_model_spec(spec or (s.llm_eval_model if for_evals else s.llm_model))
    defaults = GenerationDefaults(s.llm_max_tokens, s.llm_temperature, s.llm_effort)

    if ms.config.kind == "anthropic":
        return AnthropicClient(
            ms.model,
            api_key=resolve_endpoint(ms.provider, s).api_key,  # None: the SDK reads the env
            pricing=pricing or price_for(ms, s),
            defaults=defaults,
            max_retries=s.llm_max_retries,
            timeout_s=s.llm_timeout_s,
        )

    ep = require_endpoint(ms.provider, s)  # fails on a missing key before any network call
    assert ep.base_url and ep.api_key  # guaranteed by require_endpoint
    return OpenAICompatClient(
        provider=ms.provider,
        model=ms.model,
        base_url=ep.base_url,
        api_key=ep.api_key,
        headers=ep.headers or None,
        max_tokens_param=ms.config.max_tokens_param,
        pricing=pricing or price_for(ms, s),
        defaults=defaults,
        max_retries=s.llm_max_retries,
        timeout_s=s.llm_timeout_s,
    )


def get_app_llm_client(spec: str | None = None, *, settings: Settings | None = None) -> LLMClient:
    """The app's client: `spec` (default FAA_LLM_MODEL), then FAA_LLM_FALLBACK_MODELS in
    order if its provider fails (rate limit, outage, unserved). One model, no wrapper,
    when no fallbacks are set. Not for probes or evals."""
    from faa.llm.fallback import FallbackClient

    s = settings or get_settings()
    first = spec or s.llm_model
    chain = [first] + [
        m.strip() for m in s.llm_fallback_models.split(",") if m.strip() and m.strip() != first
    ]
    if len(chain) == 1:
        return get_llm_client(first, settings=s)
    return FallbackClient([get_llm_client(m, settings=s) for m in chain])
