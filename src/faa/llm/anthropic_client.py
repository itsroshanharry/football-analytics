"""Anthropic Claude adapter (default provider)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from faa.llm.types import (
    Effort,
    LLMError,
    LLMRefusalError,
    LLMResponse,
    Message,
    StopReason,
    TextPart,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
)

PROVIDER = "anthropic"
# Server-side refusal fallback: on a policy decline the API re-runs the request on the
# model's default fallback inside the same call. On models without fallbacks the
# request simply runs on the requested model.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "stop_sequence": "end_turn",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
}


def to_anthropic_messages(messages: Sequence[Message]) -> list[dict[str, Any]]:
    """Convert neutral messages to Anthropic `messages` params (pure)."""
    out: list[dict[str, Any]] = []
    for msg in messages:
        if msg.role == "assistant" and msg.raw_content is not None and msg.raw_provider == PROVIDER:
            # Replay Claude's own blocks unchanged (keeps thinking blocks valid).
            out.append({"role": "assistant", "content": list(msg.raw_content)})
            continue
        if isinstance(msg.content, str):
            out.append({"role": msg.role, "content": msg.content})
            continue
        blocks: list[dict[str, Any]] = []
        for part in msg.content:
            if isinstance(part, TextPart):
                blocks.append({"type": "text", "text": part.text})
            elif isinstance(part, ToolCall):
                blocks.append(
                    {"type": "tool_use", "id": part.id, "name": part.name, "input": part.arguments}
                )
            elif isinstance(part, ToolResult):
                blocks.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": part.tool_call_id,
                        "content": part.content,
                        "is_error": part.is_error,
                    }
                )
        out.append({"role": msg.role, "content": blocks})
    return out


def to_anthropic_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    """Convert neutral tool specs to Anthropic tool definitions (pure)."""
    defs: list[dict[str, Any]] = []
    for t in tools:
        d: dict[str, Any] = {
            "name": t.name,
            "description": t.description,
            "input_schema": t.input_schema,
        }
        if t.strict:
            d["strict"] = True
        defs.append(d)
    return defs


def from_anthropic_response(response: Any) -> LLMResponse:
    """Convert an SDK Message to a neutral LLMResponse (pure; duck-typed for tests)."""
    texts: list[str] = []
    calls: list[ToolCall] = []
    for block in response.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(block.input)))
    u = response.usage
    usage = Usage(
        input_tokens=getattr(u, "input_tokens", 0) or 0,
        output_tokens=getattr(u, "output_tokens", 0) or 0,
        cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
    )
    return LLMResponse(
        text="".join(texts),
        tool_calls=calls,
        stop_reason=_STOP_REASONS.get(response.stop_reason or "", "other"),
        model=response.model,
        usage=usage,
        provider=PROVIDER,
        raw_content=list(response.content),
    )


class AnthropicClient:
    provider = PROVIDER

    def __init__(self, model: str, api_key: str | None = None, sdk_client: Any = None) -> None:
        self.model = model
        if sdk_client is None:
            import anthropic

            # api_key=None lets the SDK resolve credentials from the environment.
            sdk_client = anthropic.Anthropic(api_key=api_key)
        self._client = sdk_client

    def complete(
        self,
        messages: Sequence[Message],
        *,
        system: str | None = None,
        tools: Sequence[ToolSpec] | None = None,
        max_tokens: int = 16000,
        effort: Effort | None = None,
    ) -> LLMResponse:
        import anthropic

        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": to_anthropic_messages(messages),
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = to_anthropic_tools(tools)
        if effort:
            kwargs["output_config"] = {"effort": effort}

        try:
            response = self._client.beta.messages.create(**kwargs)
        except (anthropic.BadRequestError, anthropic.AuthenticationError) as e:
            raise LLMError(f"Anthropic request rejected: {e}") from e
        except anthropic.RateLimitError as e:
            raise LLMError("Anthropic rate limit hit after retries") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Anthropic API error {e.status_code}: {e}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Could not reach the Anthropic API") from e

        result = from_anthropic_response(response)
        if result.stop_reason == "refusal":
            raise LLMRefusalError("Claude declined the request (fallback chain included)")
        return result
