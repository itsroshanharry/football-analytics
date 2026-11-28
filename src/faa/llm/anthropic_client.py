"""Anthropic Claude adapter (native SDK)."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

from faa.llm.pricing import ModelPricing
from faa.llm.types import (
    Effort,
    GenerationDefaults,
    LLMProviderError,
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


def from_anthropic_response(
    response: Any, *, pricing: ModelPricing | None = None, latency_s: float | None = None
) -> LLMResponse:
    """Convert an SDK Message to a neutral LLMResponse (pure; duck-typed for tests)."""
    texts: list[str] = []
    calls: list[ToolCall] = []
    for block in response.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(block.input)))
    u = response.usage
    # Anthropic's input_tokens already excludes cache reads/writes.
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
        raw_stop_reason=response.stop_reason,
        latency_s=latency_s,
        cost_usd=pricing.cost(usage) if pricing else None,
    )


class AnthropicClient:
    provider = PROVIDER

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        *,
        pricing: ModelPricing | None = None,
        defaults: GenerationDefaults | None = None,
        max_retries: int = 4,
        timeout_s: float = 120.0,
        sdk_client: Any = None,
    ) -> None:
        self.model = model
        self.pricing = pricing
        self.defaults = defaults or GenerationDefaults()
        if sdk_client is None:
            import anthropic

            # api_key=None lets the SDK resolve credentials from the environment.
            sdk_client = anthropic.Anthropic(
                api_key=api_key, max_retries=max_retries, timeout=timeout_s
            )
        self._client = sdk_client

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
        """`temperature` is not sent: current Claude models reject sampling parameters.

        Determinism on Claude comes from low effort + structured output instead.
        """
        import anthropic

        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens or self.defaults.max_tokens,
            "messages": to_anthropic_messages(messages),
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = to_anthropic_tools(tools)
        output_config: dict[str, Any] = {}
        chosen_effort = effort or self.defaults.effort
        if chosen_effort:
            output_config["effort"] = chosen_effort
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        if output_config:
            kwargs["output_config"] = output_config

        start = time.perf_counter()
        try:
            response = self._client.beta.messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            raise LLMProviderError(
                "anthropic: rate limited after retries", status_code=429, retryable=True
            ) from e
        except anthropic.APIStatusError as e:
            raise LLMProviderError(
                f"anthropic {e.status_code}: {e.message}",
                status_code=e.status_code,
                retryable=e.status_code >= 500,
            ) from e
        except anthropic.APIConnectionError as e:
            raise LLMProviderError("anthropic: connection failed", retryable=True) from e
        latency = time.perf_counter() - start
        # Refusals/truncations are returned, not raised, so their cost is still counted.
        return from_anthropic_response(response, pricing=self.pricing, latency_s=latency)
