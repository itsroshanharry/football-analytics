"""Adapter for every OpenAI-compatible Chat Completions provider.

Serves Prime Inference (default for evals), OpenAI, Groq, Azure OpenAI (v1 API) and
any custom OpenAI-compatible server. Provider differences live in `ProviderConfig`.
"""

from __future__ import annotations

import json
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

_FINISH_REASONS: dict[str, StopReason] = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "length": "max_tokens",
    "content_filter": "refusal",
}

# OpenAI-style reasoning_effort only goes up to "high".
_EFFORT_MAP: dict[str, str] = {
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "high",
    "max": "high",
}


def to_openai_messages(messages: Sequence[Message], system: str | None) -> list[dict[str, Any]]:
    """Neutral messages -> Chat Completions messages (pure)."""
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for msg in messages:
        if isinstance(msg.content, str):
            out.append({"role": msg.role, "content": msg.content})
            continue
        texts = [p.text for p in msg.content if isinstance(p, TextPart)]
        calls = [p for p in msg.content if isinstance(p, ToolCall)]
        results = [p for p in msg.content if isinstance(p, ToolResult)]
        if msg.role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": "".join(texts) or None}
            if calls:
                entry["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                    }
                    for c in calls
                ]
            out.append(entry)
            continue
        # User turn: tool results become `tool` messages, then any user text.
        for r in results:
            content = f"ERROR: {r.content}" if r.is_error else r.content
            out.append({"role": "tool", "tool_call_id": r.tool_call_id, "content": content})
        if texts:
            out.append({"role": "user", "content": "".join(texts)})
    return out


def to_openai_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    defs: list[dict[str, Any]] = []
    for t in tools:
        fn: dict[str, Any] = {
            "name": t.name,
            "description": t.description,
            "parameters": t.input_schema,
        }
        if t.strict:
            fn["strict"] = True
        defs.append({"type": "function", "function": fn})
    return defs


def _parse_tool_call(tc: Any) -> ToolCall:
    raw = tc.function.arguments or ""
    try:
        args = json.loads(raw) if raw.strip() else {}
        if not isinstance(args, dict):
            raise ValueError("arguments are not a JSON object")
        return ToolCall(id=tc.id, name=tc.function.name, arguments=args)
    except ValueError as e:  # json.JSONDecodeError is a ValueError
        return ToolCall(id=tc.id, name=tc.function.name, arguments={}, parse_error=f"{e}: {raw!r}")


def parse_usage(u: Any) -> Usage:
    """Normalise OpenAI usage: input_tokens excludes cached prompt tokens (pure)."""
    if u is None:
        return Usage()
    prompt = getattr(u, "prompt_tokens", 0) or 0
    pdet = getattr(u, "prompt_tokens_details", None)
    cached = (getattr(pdet, "cached_tokens", 0) or 0) if pdet else 0
    cdet = getattr(u, "completion_tokens_details", None)
    reasoning = (getattr(cdet, "reasoning_tokens", 0) or 0) if cdet else 0
    return Usage(
        input_tokens=max(prompt - cached, 0),
        output_tokens=getattr(u, "completion_tokens", 0) or 0,
        reasoning_tokens=reasoning,
        cache_read_input_tokens=cached,
    )


def from_openai_response(
    response: Any, *, provider: str, pricing: ModelPricing | None, latency_s: float | None
) -> LLMResponse:
    """Chat Completions response -> LLMResponse (pure; duck-typed for tests)."""
    if not response.choices:
        raise LLMProviderError(f"{provider}: response had no choices")
    choice = response.choices[0]
    msg = choice.message
    usage = parse_usage(response.usage)
    finish = choice.finish_reason or ""
    return LLMResponse(
        text=msg.content or "",
        tool_calls=[_parse_tool_call(tc) for tc in (msg.tool_calls or [])],
        stop_reason=_FINISH_REASONS.get(finish, "other"),
        model=response.model or "",
        usage=usage,
        provider=provider,
        raw_stop_reason=finish or None,
        latency_s=latency_s,
        cost_usd=pricing.cost(usage) if pricing else None,
    )


class OpenAICompatClient:
    def __init__(
        self,
        *,
        provider: str,
        model: str,
        base_url: str,
        api_key: str,
        pricing: ModelPricing | None = None,
        defaults: GenerationDefaults | None = None,
        max_tokens_param: str = "max_tokens",
        supports_reasoning_effort: bool = True,
        default_headers: dict[str, str] | None = None,
        max_retries: int = 4,
        timeout_s: float = 120.0,
        sdk_client: Any = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.pricing = pricing
        self.defaults = defaults or GenerationDefaults()
        self._max_tokens_param = max_tokens_param
        self._supports_effort = supports_reasoning_effort
        if sdk_client is None:
            import openai

            # The SDK retries 408/409/429/5xx and connection errors with backoff.
            sdk_client = openai.OpenAI(
                base_url=base_url,
                api_key=api_key,
                max_retries=max_retries,
                timeout=timeout_s,
                default_headers=default_headers,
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
        import openai

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": to_openai_messages(messages, system),
            self._max_tokens_param: max_tokens or self.defaults.max_tokens,
            "temperature": self.defaults.temperature if temperature is None else temperature,
        }
        if tools:
            kwargs["tools"] = to_openai_tools(tools)
        if json_schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "schema": json_schema, "strict": True},
            }
        chosen_effort = effort or self.defaults.effort
        if chosen_effort and self._supports_effort:
            kwargs["extra_body"] = {"reasoning_effort": _EFFORT_MAP[chosen_effort]}

        start = time.perf_counter()
        try:
            response = self._client.chat.completions.create(**kwargs)
        except openai.RateLimitError as e:
            raise LLMProviderError(
                f"{self.provider}: rate limited after retries", status_code=429, retryable=True
            ) from e
        except openai.APIStatusError as e:
            raise LLMProviderError(
                f"{self.provider} {e.status_code}: {e.message}",
                status_code=e.status_code,
                retryable=e.status_code >= 500,
            ) from e
        except (openai.APIConnectionError, openai.APITimeoutError) as e:
            raise LLMProviderError(f"{self.provider}: connection failed", retryable=True) from e
        latency = time.perf_counter() - start

        # Refusals and truncations are returned, not raised, so their cost is still counted.
        return from_openai_response(
            response, provider=self.provider, pricing=self.pricing, latency_s=latency
        )
