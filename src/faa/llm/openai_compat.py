"""Adapter for the OpenAI Chat Completions protocol.

One adapter serves every provider that speaks it: Prime Inference (default), OpenAI,
Groq and any custom OpenAI-compatible server. Per-provider differences (base URL,
key, max-tokens parameter name) come from `faa.llm.providers`.
"""

from __future__ import annotations

import json
from types import ModuleType
from typing import Any

import openai

from faa.llm.base import BaseClient
from faa.llm.pricing import ModelPricing
from faa.llm.types import (
    GenerationDefaults,
    LLMProviderError,
    LLMRequest,
    LLMResponse,
    Message,
    StopReason,
    TextPart,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
)

_STOP_REASONS: dict[str, StopReason] = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "length": "max_tokens",
    "content_filter": "refusal",
}
# OpenAI-style reasoning_effort stops at "high".
_EFFORT = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}


# --- Neutral -> Chat Completions ------------------------------------------------------


def to_openai_messages(messages: list[Message], system: str | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
    for msg in messages:
        if isinstance(msg.content, str):
            out.append({"role": msg.role, "content": msg.content})
            continue
        text = "".join(p.text for p in msg.content if isinstance(p, TextPart))
        if msg.role == "assistant":
            calls = [p for p in msg.content if isinstance(p, ToolCall)]
            entry: dict[str, Any] = {"role": "assistant", "content": text or None}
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
        # User turn: each tool result is its own "tool" message, then any user text.
        for r in (p for p in msg.content if isinstance(p, ToolResult)):
            content = f"ERROR: {r.content}" if r.is_error else r.content
            out.append({"role": "tool", "tool_call_id": r.tool_call_id, "content": content})
        if text:
            out.append({"role": "user", "content": text})
    return out


def to_openai_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.input_schema,
                **({"strict": True} if t.strict else {}),
            },
        }
        for t in tools
    ]


# --- Chat Completions -> neutral ------------------------------------------------------


def parse_tool_call(tc: Any) -> ToolCall:
    raw = tc.function.arguments or ""
    try:
        args = json.loads(raw) if raw.strip() else {}
        if not isinstance(args, dict):
            raise ValueError("arguments are not a JSON object")
    except ValueError as e:  # json.JSONDecodeError is a ValueError
        return ToolCall(tc.id, tc.function.name, {}, parse_error=f"{e}: {raw!r}")
    return ToolCall(tc.id, tc.function.name, args)


def parse_usage(u: Any) -> Usage:
    """OpenAI's prompt_tokens includes cached tokens; split them out."""
    if u is None:
        return Usage()
    pdet, cdet = (
        getattr(u, "prompt_tokens_details", None),
        getattr(u, "completion_tokens_details", None),
    )
    cached = getattr(pdet, "cached_tokens", 0) or 0
    return Usage(
        input_tokens=max((u.prompt_tokens or 0) - cached, 0),
        output_tokens=u.completion_tokens or 0,
        reasoning_tokens=getattr(cdet, "reasoning_tokens", 0) or 0,
        cache_read_input_tokens=cached,
    )


def parse_response(raw: Any) -> LLMResponse:
    if not raw.choices:
        raise LLMProviderError("response had no choices")
    choice = raw.choices[0]
    finish = choice.finish_reason or ""
    return LLMResponse(
        text=choice.message.content or "",
        tool_calls=[parse_tool_call(tc) for tc in choice.message.tool_calls or []],
        stop_reason=_STOP_REASONS.get(finish, "other"),
        model=raw.model or "",
        usage=parse_usage(raw.usage),
        raw_stop_reason=finish or None,
    )


# --- Client ---------------------------------------------------------------------------


class OpenAICompatClient(BaseClient):
    def __init__(
        self,
        *,
        provider: str,
        model: str,
        base_url: str,
        api_key: str,
        headers: dict[str, str] | None = None,
        max_tokens_param: str = "max_tokens",
        pricing: ModelPricing | None = None,
        defaults: GenerationDefaults | None = None,
        max_retries: int = 4,
        timeout_s: float = 120.0,
        sdk_client: Any = None,
        async_sdk_client: Any = None,
    ) -> None:
        super().__init__(model, pricing=pricing, defaults=defaults)
        self.provider = provider
        self.max_tokens_param = max_tokens_param
        # The SDK retries 408/409/429/5xx and connection errors with backoff.
        self._sdk_args: dict[str, Any] = {
            "base_url": base_url,
            "api_key": api_key,
            "default_headers": headers,
            "max_retries": max_retries,
            "timeout": timeout_s,
        }
        # SDK clients are created on first use; tests inject fakes.
        self._sync_client = sdk_client
        self._async_client = async_sdk_client

    @property
    def sdk(self) -> ModuleType:
        return openai

    def build_kwargs(self, req: LLMRequest) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": to_openai_messages(req.messages, req.system),
            self.max_tokens_param: req.max_tokens,
            "temperature": req.temperature,  # always explicit
        }
        if req.tools:
            kwargs["tools"] = to_openai_tools(req.tools)
        if req.json_schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "schema": req.json_schema, "strict": True},
            }
        if req.effort:
            kwargs["extra_body"] = {"reasoning_effort": _EFFORT[req.effort]}
        return kwargs

    def parse(self, raw: Any) -> LLMResponse:
        return parse_response(raw)

    def send(self, kwargs: dict[str, Any]) -> Any:
        if self._sync_client is None:
            self._sync_client = openai.OpenAI(**self._sdk_args)
        return self._sync_client.chat.completions.create(**kwargs)

    async def asend(self, kwargs: dict[str, Any]) -> Any:
        if self._async_client is None:
            self._async_client = openai.AsyncOpenAI(**self._sdk_args)
        return await self._async_client.chat.completions.create(**kwargs)
