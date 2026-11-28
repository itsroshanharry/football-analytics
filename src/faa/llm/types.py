"""Provider-neutral types: messages, tools, requests, responses, errors.

Agent code uses only these; each adapter translates them to and from its SDK.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["user", "assistant"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]
StopReason = Literal["end_turn", "tool_use", "max_tokens", "refusal", "other"]


# --- Conversation -------------------------------------------------------------------


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # Set when the model sent arguments that were not valid JSON (a model mistake,
    # not a provider error). `arguments` is then empty.
    parse_error: str | None = None


@dataclass(frozen=True)
class ToolResult:
    tool_call_id: str
    content: str  # JSON-serialised tool output
    is_error: bool = False


ContentPart = TextPart | ToolCall | ToolResult


@dataclass(frozen=True)
class Message:
    role: Role
    content: str | list[ContentPart]
    # Claude only: the assistant turn's original content blocks, replayed unchanged so
    # its thinking blocks stay valid in a tool loop. Other adapters ignore it.
    raw_content: list[Any] | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]  # JSON Schema for the arguments
    strict: bool = False

    def validate_args(self, args: dict[str, Any]) -> list[str]:
        """Problems with a call's arguments against `input_schema` (empty if valid)."""
        from jsonschema import Draft202012Validator

        validator = Draft202012Validator(self.input_schema)
        return [
            f"{'/'.join(map(str, e.absolute_path)) or 'arguments'}: {e.message}"
            for e in validator.iter_errors(args)
        ]


# --- One request / response -----------------------------------------------------------


@dataclass(frozen=True)
class GenerationDefaults:
    """Used when a call leaves a knob unset. `max_tokens` is never unbounded."""

    max_tokens: int = 4096
    temperature: float = 0.0
    effort: Effort | None = None


@dataclass(frozen=True)
class LLMRequest:
    """A fully resolved request: every cost-relevant knob has a concrete value."""

    messages: list[Message]
    system: str | None
    tools: list[ToolSpec]
    max_tokens: int
    temperature: float
    effort: Effort | None
    json_schema: dict[str, Any] | None  # ask for structured output matching this schema


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0  # uncached input only; cache reads are counted separately
    output_tokens: int = 0  # billed output, including any hidden reasoning
    reasoning_tokens: int = 0  # as reported by the provider (often under-reported)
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
    raw_stop_reason: str | None = None
    raw_content: list[Any] | None = None  # see Message.raw_content
    latency_s: float | None = None
    cost_usd: float | None = None  # measured; None when the model's price is unknown

    @property
    def truncated(self) -> bool:
        """Cut off at max_tokens. Never score a truncated answer as a normal one."""
        return self.stop_reason == "max_tokens"

    def to_message(self) -> Message:
        """The assistant turn to append before sending tool results back."""
        parts: list[ContentPart] = [TextPart(self.text)] if self.text else []
        parts.extend(self.tool_calls)
        return Message("assistant", parts, raw_content=self.raw_content)


# --- Errors -------------------------------------------------------------------------


class LLMError(RuntimeError):
    """Base class for LLM failures the caller should handle."""


class LLMProviderError(LLMError):
    """The provider failed (after SDK retries): rate limit, 5xx, network, bad key, 404.

    Kept apart from model mistakes in probes and evals: an error is not an answer.
    """

    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class BudgetExceededError(LLMError):
    """A run's measured spend reached its budget."""
