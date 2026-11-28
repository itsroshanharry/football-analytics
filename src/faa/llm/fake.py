"""Deterministic scripted client for tests and offline development."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from faa.llm.types import Effort, LLMResponse, Message, ToolSpec


@dataclass
class RecordedCall:
    messages: list[Message]
    system: str | None
    tools: list[ToolSpec]


@dataclass
class ScriptedLLMClient:
    """Returns pre-set responses in order and records every call."""

    responses: list[LLMResponse]
    provider: str = "fake"
    model: str = "fake-model"
    calls: list[RecordedCall] = field(default_factory=list)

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
        self.calls.append(RecordedCall(list(messages), system, list(tools or [])))
        if not self.responses:
            raise RuntimeError("ScriptedLLMClient ran out of scripted responses")
        return self.responses.pop(0)

    async def acomplete(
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
        return self.complete(messages, system=system, tools=tools)
