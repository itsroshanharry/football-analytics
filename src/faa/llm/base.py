"""The provider-agnostic client interface the agent depends on."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from faa.llm.types import Effort, LLMResponse, Message, ToolSpec


@runtime_checkable
class LLMClient(Protocol):
    """One request/response turn. The agent (LangGraph) owns the tool loop."""

    provider: str
    model: str

    def complete(
        self,
        messages: Sequence[Message],
        *,
        system: str | None = None,
        tools: Sequence[ToolSpec] | None = None,
        max_tokens: int = 16000,
        effort: Effort | None = None,
    ) -> LLMResponse: ...
