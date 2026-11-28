"""Adapter for the Anthropic Messages API (native SDK).

Kept native rather than going through an OpenAI-compatible shim, because current
Claude models always think: their thinking blocks must be replayed unchanged in a
tool loop, and the server-side refusal fallback is only on the native API.
Claude is also reachable through Prime's gateway (`prime:anthropic/...`).
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

import anthropic

from faa.llm.base import BaseClient
from faa.llm.pricing import ModelPricing
from faa.llm.types import (
    GenerationDefaults,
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

PROVIDER = "anthropic"
# On a policy decline the API re-runs the request on the model's default fallback
# inside the same call. On models without fallbacks the request just runs as is.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "stop_sequence": "end_turn",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
}


# --- Neutral -> Messages API ----------------------------------------------------------


def _block(part: TextPart | ToolCall | ToolResult) -> dict[str, Any]:
    if isinstance(part, TextPart):
        return {"type": "text", "text": part.text}
    if isinstance(part, ToolCall):
        return {"type": "tool_use", "id": part.id, "name": part.name, "input": part.arguments}
    return {
        "type": "tool_result",
        "tool_use_id": part.tool_call_id,
        "content": part.content,
        "is_error": part.is_error,
    }


def to_anthropic_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages:
        if msg.role == "assistant" and msg.raw_content is not None:
            content: Any = list(msg.raw_content)  # replay Claude's own blocks unchanged
        elif isinstance(msg.content, str):
            content = msg.content
        else:
            content = [_block(p) for p in msg.content]
        out.append({"role": msg.role, "content": content})
    return out


def to_anthropic_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "description": t.description,
            "input_schema": t.input_schema,
            **({"strict": True} if t.strict else {}),
        }
        for t in tools
    ]


# --- Messages API -> neutral ----------------------------------------------------------


def parse_response(raw: Any) -> LLMResponse:
    blocks = list(raw.content)
    u = raw.usage  # input_tokens already excludes cache reads/writes
    return LLMResponse(
        text="".join(b.text for b in blocks if b.type == "text"),
        tool_calls=[ToolCall(b.id, b.name, dict(b.input)) for b in blocks if b.type == "tool_use"],
        stop_reason=_STOP_REASONS.get(raw.stop_reason or "", "other"),
        model=raw.model,
        usage=Usage(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        ),
        raw_stop_reason=raw.stop_reason,
        raw_content=blocks,
    )


# --- Client ---------------------------------------------------------------------------


class AnthropicClient(BaseClient):
    provider = PROVIDER

    def __init__(
        self,
        model: str,
        *,
        api_key: str | None = None,
        pricing: ModelPricing | None = None,
        defaults: GenerationDefaults | None = None,
        max_retries: int = 4,
        timeout_s: float = 120.0,
        sdk_client: Any = None,
        async_sdk_client: Any = None,
    ) -> None:
        super().__init__(model, pricing=pricing, defaults=defaults)
        # api_key=None lets the SDK resolve credentials from the environment.
        self._sdk_args: dict[str, Any] = {
            "api_key": api_key,
            "max_retries": max_retries,
            "timeout": timeout_s,
        }
        # SDK clients are created on first use; tests inject fakes.
        self._sync_client = sdk_client
        self._async_client = async_sdk_client

    @property
    def sdk(self) -> ModuleType:
        return anthropic

    def build_kwargs(self, req: LLMRequest) -> dict[str, Any]:
        """`temperature` is not sent: current Claude models reject sampling parameters."""
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": req.max_tokens,
            "messages": to_anthropic_messages(req.messages),
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }
        if req.system:
            kwargs["system"] = req.system
        if req.tools:
            kwargs["tools"] = to_anthropic_tools(req.tools)
        output_config: dict[str, Any] = {}
        if req.effort:
            output_config["effort"] = req.effort
        if req.json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": req.json_schema}
        if output_config:
            kwargs["output_config"] = output_config
        return kwargs

    def parse(self, raw: Any) -> LLMResponse:
        return parse_response(raw)

    def send(self, kwargs: dict[str, Any]) -> Any:
        if self._sync_client is None:
            self._sync_client = anthropic.Anthropic(**self._sdk_args)
        return self._sync_client.beta.messages.create(**kwargs)

    async def asend(self, kwargs: dict[str, Any]) -> Any:
        if self._async_client is None:
            self._async_client = anthropic.AsyncAnthropic(**self._sdk_args)
        return await self._async_client.beta.messages.create(**kwargs)
