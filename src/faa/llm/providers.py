"""Provider registry, model specs and endpoint resolution.

A model is named `"<provider>:<model id>"`, e.g. `prime:openai/gpt-oss-120b`,
`anthropic:claude-opus-5-5`, `openai:gpt-5-mini`. Switching model or provider is a
config change (`FAA_LLM_MODEL`), never a code change.

Adding an OpenAI-compatible provider = one `PROVIDERS` entry + one key setting.
Azure OpenAI's v1 API, vLLM, LiteLLM or OpenRouter work through `custom`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from faa.config import Settings

ProviderKind = Literal["anthropic", "openai_compat"]


@dataclass(frozen=True)
class ProviderConfig:
    kind: ProviderKind
    key_setting: str  # Settings attribute holding the API key
    base_url: str | None = None  # fixed URL, or None to read `base_url_setting`
    base_url_setting: str | None = None
    live_pricing: bool = False  # prices published on GET /models (Prime)
    max_tokens_param: str = "max_tokens"  # OpenAI's own API wants max_completion_tokens


PROVIDERS: dict[str, ProviderConfig] = {
    "prime": ProviderConfig(
        "openai_compat",
        "prime_api_key",
        base_url="https://api.pinference.ai/api/v1",
        live_pricing=True,
    ),
    "anthropic": ProviderConfig("anthropic", "anthropic_api_key"),
    "openai": ProviderConfig(
        "openai_compat",
        "openai_api_key",
        base_url="https://api.openai.com/v1",
        max_tokens_param="max_completion_tokens",
    ),
    "groq": ProviderConfig(
        "openai_compat", "groq_api_key", base_url="https://api.groq.com/openai/v1"
    ),
    "custom": ProviderConfig(
        "openai_compat", "custom_llm_api_key", base_url_setting="custom_llm_base_url"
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
    provider, model = provider.strip().lower(), model.strip()
    if not sep or not provider or not model:
        raise ValueError(f"Model spec must look like 'provider:model', got {spec!r}")
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider {provider!r} in {spec!r}; known: {sorted(PROVIDERS)}")
    return ModelSpec(provider, model)


@dataclass(frozen=True)
class Endpoint:
    base_url: str | None
    api_key: str | None
    headers: dict[str, str] = field(default_factory=dict)


def resolve_endpoint(provider: str, settings: Settings) -> Endpoint:
    """Base URL, API key and extra headers for a provider, from settings."""
    cfg = PROVIDERS[provider]
    key = getattr(settings, cfg.key_setting)
    base_url = cfg.base_url or (
        getattr(settings, cfg.base_url_setting) if cfg.base_url_setting else None
    )
    headers = (
        {"X-Prime-Team-ID": settings.prime_team_id}
        if provider == "prime" and settings.prime_team_id
        else {}
    )
    return Endpoint(base_url, key.get_secret_value() if key else None, headers)


def require_endpoint(provider: str, settings: Settings) -> Endpoint:
    """Like resolve_endpoint, but fails clearly when the URL or key is missing."""
    ep = resolve_endpoint(provider, settings)
    cfg = PROVIDERS[provider]
    missing = [
        setting.upper()
        for setting, value in ((cfg.base_url_setting, ep.base_url), (cfg.key_setting, ep.api_key))
        if setting and not value
    ]
    if missing:
        raise ValueError(f"Provider {provider!r} needs {' and '.join(missing)} in .env")
    return ep
