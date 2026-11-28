"""Provider-neutral message and response types.

Agent code talks to these types only; each provider adapter converts to and from
its own SDK format. Assistant turns keep the provider's raw content blocks so that
a tool loop can replay them unchanged (required for thinking blocks on Claude).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["user", "assistant"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]
StopReason = Literal["end_turn", "tool_use", "max_tokens", "refusal", "other"]


@dataclass(frozen=True)
class TextPart:
    text: str
    type: Literal["text"] = "text"


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    type: Literal["tool_call"] = "tool_call"


@dataclass(frozen=True)
class ToolResult:
    tool_call_id: str
    content: str  # JSON-serialised tool output
    is_error: bool = False
    type: Literal["tool_result"] = "tool_result"


ContentPart = TextPart | ToolCall | ToolResult


@dataclass(frozen=True)
class Message:
    role: Role
    content: str | list[ContentPart]
    # Provider-native content blocks for an assistant turn, replayed verbatim by the
    # adapter that produced them. Never inspected by agent code.
    raw_content: list[Any] | None = None
    raw_provider: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    strict: bool = False


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass(frozen=True)
class LLMResponse:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: StopReason
    model: str
    usage: Usage = field(default_factory=Usage)
    provider: str = ""
    raw_content: list[Any] | None = None

    def to_message(self) -> Message:
        """The assistant turn to append to the conversation before tool results."""
        parts: list[ContentPart] = []
        if self.text:
            parts.append(TextPart(self.text))
        parts.extend(self.tool_calls)
        return Message(
            role="assistant",
            content=parts,
            raw_content=self.raw_content,
            raw_provider=self.provider,
        )


class LLMError(RuntimeError):
    """Raised for provider failures the caller should handle (after SDK retries)."""


class LLMRefusalError(LLMError):
    """The model (and any fallback chain) declined the request."""
