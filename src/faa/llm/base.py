"""The provider-agnostic client interface the agent depends on."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from faa.llm.types import Effort, LLMResponse, Message, ToolSpec


@runtime_checkable
class LLMClient(Protocol):
    """One request/response turn. The agent (LangGraph) owns the tool loop.

    Cost-safety rules (docs/LLM_PROVIDERS.md): `max_tokens` is always capped,
    `temperature` is always explicit (where the model accepts it), and truncation is
    reported via `LLMResponse.truncated`.
    """

    provider: str
    model: str

    def complete(
        self,
        messages: Sequence[Message],
        *,
        system: str | None = None,
        tools: Sequence[ToolSpec] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        effort: Effort | None = None,
        json_schema: dict[str, Any] | None = None,
    ) -> LLMResponse:
        """`json_schema` requests structured output matching that JSON Schema.

        `None` for max_tokens/temperature/effort means "use the client's configured
        default", never "uncapped" or "provider default".
        """
        ...
