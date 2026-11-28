"""Provider registry and model specs.

A model is named by a spec string `"<provider>:<model id>"`, for example
`prime:openai/gpt-oss-120b`, `anthropic:claude-opus-5-5` or `openai:gpt-5-mini`.
Switching model or provider is a config change (`FAA_LLM_MODEL`), never a code change.
Only Anthropic uses its own SDK; every other provider speaks the OpenAI Chat
Completions API, so one adapter serves them all.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ProviderKind = Literal["anthropic", "openai_compat"]


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    kind: ProviderKind
    # Settings attribute holding the API key, e.g. "prime_api_key".
    api_key_setting: str
    base_url: str | None = None
    # Settings attribute holding the base URL, when it is per-deployment (Azure, custom).
    base_url_setting: str | None = None
    # Prime publishes live prices on GET /models, so costs can be computed from usage.
    live_pricing: bool = False
    # Accepts `reasoning_effort` (OpenAI-style) for reasoning models.
    supports_reasoning_effort: bool = True
    # OpenAI's own API wants max_completion_tokens; most compatible servers take max_tokens.
    max_tokens_param: str = "max_tokens"


PROVIDERS: dict[str, ProviderConfig] = {
    "anthropic": ProviderConfig("anthropic", "anthropic", "anthropic_api_key"),
    "prime": ProviderConfig(
        "prime",
        "openai_compat",
        "prime_api_key",
        base_url="https://api.pinference.ai/api/v1",
        live_pricing=True,
    ),
    "openai": ProviderConfig(
        "openai",
        "openai_compat",
        "openai_api_key",
        base_url="https://api.openai.com/v1",
        max_tokens_param="max_completion_tokens",
    ),
    "groq": ProviderConfig(
        "groq", "openai_compat", "groq_api_key", base_url="https://api.groq.com/openai/v1"
    ),
    # Azure OpenAI v1 API: base URL is "<endpoint>/openai/v1/"; model = deployment name.
    "azure": ProviderConfig(
        "azure",
        "openai_compat",
        "azure_openai_api_key",
        base_url_setting="azure_openai_base_url",
        max_tokens_param="max_completion_tokens",
    ),
    # Any other OpenAI-compatible server (vLLM, LiteLLM proxy, OpenRouter, ...).
    "custom": ProviderConfig(
        "custom", "openai_compat", "custom_llm_api_key", base_url_setting="custom_llm_base_url"
    ),
}


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"

    @property
    def config(self) -> ProviderConfig:
        return PROVIDERS[self.provider]


def parse_model_spec(spec: str) -> ModelSpec:
    """Parse `"provider:model"`. The model part may itself contain '/' or ':'."""
    provider, sep, model = spec.partition(":")
    provider = provider.strip().lower()
    model = model.strip()
    if not sep or not provider or not model:
        raise ValueError(f"Model spec must look like 'provider:model', got {spec!r}")
    if provider not in PROVIDERS:
        known = ", ".join(sorted(PROVIDERS))
        raise ValueError(f"Unknown LLM provider {provider!r} in {spec!r}; known: {known}")
    return ModelSpec(provider, model)
