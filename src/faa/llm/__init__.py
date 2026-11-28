"""Provider-agnostic LLM wrapper. Default provider: Anthropic Claude.

Keys come from the environment only (see `.env.example`).
"""

from __future__ import annotations

from faa.config import Settings, get_settings
from faa.llm.base import LLMClient
from faa.llm.types import (
    LLMError,
    LLMRefusalError,
    LLMResponse,
    Message,
    TextPart,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
)

__all__ = [
    "LLMClient",
    "LLMError",
    "LLMRefusalError",
    "LLMResponse",
    "Message",
    "TextPart",
    "ToolCall",
    "ToolResult",
    "ToolSpec",
    "Usage",
    "get_llm_client",
]


def get_llm_client(
    settings: Settings | None = None, *, model: str | None = None, for_evals: bool = False
) -> LLMClient:
    """Build the configured client. `for_evals` selects the cheaper CI eval model."""
    s = settings or get_settings()
    chosen = model or (s.llm_eval_model if for_evals else s.llm_model)
    if s.llm_provider == "anthropic":
        from faa.llm.anthropic_client import AnthropicClient

        key = s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else None
        return AnthropicClient(model=chosen, api_key=key)
    raise NotImplementedError(
        f"LLM provider '{s.llm_provider}' is not implemented yet; only 'anthropic' is. "
        "Groq and Azure OpenAI adapters are planned (PLAN.md §4)."
    )
