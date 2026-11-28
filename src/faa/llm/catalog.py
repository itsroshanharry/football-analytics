"""Live model catalogue for OpenAI-compatible providers (`GET /models`)."""

from __future__ import annotations

from typing import Any

from faa.config import Settings, get_settings
from faa.llm.pricing import CatalogModel, parse_catalog
from faa.llm.providers import PROVIDERS
from faa.llm.types import LLMProviderError

_CACHE: dict[str, list[CatalogModel]] = {}


def fetch_catalog_raw(provider: str, settings: Settings | None = None) -> dict[str, Any]:
    """GET /models through the openai SDK; provider-specific fields (Prime's pricing,
    serving, specs) are kept from each item's extra fields."""
    import openai

    s = settings or get_settings()
    cfg = PROVIDERS[provider]
    base_url = cfg.base_url or (getattr(s, cfg.base_url_setting) if cfg.base_url_setting else None)
    key = getattr(s, cfg.api_key_setting)
    if not base_url or key is None:
        raise LLMProviderError(f"{provider}: base URL or API key not configured")
    headers = (
        {"X-Prime-Team-ID": s.prime_team_id} if provider == "prime" and s.prime_team_id else None
    )
    client = openai.OpenAI(
        base_url=base_url, api_key=key.get_secret_value(), default_headers=headers, timeout=30.0
    )
    try:
        items = [m.model_dump() for m in client.models.list()]
    except openai.APIStatusError as e:
        raise LLMProviderError(
            f"{provider} /models {e.status_code}", status_code=e.status_code
        ) from e
    except openai.APIConnectionError as e:
        raise LLMProviderError(f"{provider} /models: connection failed", retryable=True) from e
    return {"data": items}


def fetch_catalog(provider: str, settings: Settings | None = None) -> list[CatalogModel]:
    """Fetch (once per process) a provider's model list, with prices where published."""
    if provider not in _CACHE:
        _CACHE[provider] = parse_catalog(fetch_catalog_raw(provider, settings))
    return list(_CACHE[provider])
