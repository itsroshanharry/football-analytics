"""The client interface, plus the shared logic every provider adapter reuses.

An adapter only translates: `build_kwargs` (neutral request -> SDK arguments) and
`parse` (SDK response -> neutral response), plus how to call its SDK. Defaults,
timing, error mapping and cost live here once.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from time import perf_counter
from types import ModuleType
from typing import Any, Protocol, runtime_checkable

from faa.llm.pricing import ModelPricing
from faa.llm.types import (
    Effort,
    GenerationDefaults,
    LLMProviderError,
    LLMRequest,
    LLMResponse,
    Message,
    ToolSpec,
)


@runtime_checkable
class LLMClient(Protocol):
    """One request/response turn. The agent (LangGraph) owns the tool loop.

    `None` for max_tokens/temperature/effort means "the client's configured default",
    never "uncapped" or "provider default".
    """

    @property
    def provider(self) -> str: ...

    @property
    def model(self) -> str: ...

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
    ) -> LLMResponse: ...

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
    ) -> LLMResponse: ...


@contextmanager
def provider_errors(sdk: ModuleType, provider: str) -> Iterator[None]:
    """Map SDK exceptions to LLMProviderError. Both openai and anthropic SDKs share
    these class names; their own retries (429/5xx/connection) have already run."""
    try:
        yield
    except sdk.RateLimitError as e:  # subclass of APIStatusError, so it goes first
        raise LLMProviderError(
            f"{provider}: rate limited after retries", status_code=429, retryable=True
        ) from e
    except sdk.APIStatusError as e:
        raise LLMProviderError(
            f"{provider} {e.status_code}: {e.message}",
            status_code=e.status_code,
            retryable=e.status_code >= 500,
        ) from e
    except sdk.APIConnectionError as e:  # includes timeouts
        raise LLMProviderError(f"{provider}: connection failed", retryable=True) from e


class BaseClient(ABC):
    """Template for adapters. Refusals and truncations are returned, never raised,
    so their cost is always counted."""

    provider: str

    def __init__(
        self,
        model: str,
        *,
        pricing: ModelPricing | None = None,
        defaults: GenerationDefaults | None = None,
    ) -> None:
        self.model = model
        self.pricing = pricing
        self.defaults = defaults or GenerationDefaults()

    # --- adapter hooks ------------------------------------------------------------

    @property
    @abstractmethod
    def sdk(self) -> ModuleType:
        """The SDK module, for error mapping."""

    @abstractmethod
    def build_kwargs(self, req: LLMRequest) -> dict[str, Any]: ...

    @abstractmethod
    def parse(self, raw: Any) -> LLMResponse: ...

    @abstractmethod
    def send(self, kwargs: dict[str, Any]) -> Any: ...

    @abstractmethod
    async def asend(self, kwargs: dict[str, Any]) -> Any: ...

    # --- shared logic -------------------------------------------------------------

    def _request(
        self,
        messages: Sequence[Message],
        system: str | None,
        tools: Sequence[ToolSpec] | None,
        max_tokens: int | None,
        temperature: float | None,
        effort: Effort | None,
        json_schema: dict[str, Any] | None,
    ) -> LLMRequest:
        d = self.defaults
        return LLMRequest(
            messages=list(messages),
            system=system,
            tools=list(tools or []),
            max_tokens=max_tokens or d.max_tokens,
            temperature=d.temperature if temperature is None else temperature,
            effort=effort or d.effort,
            json_schema=json_schema,
        )

    def _finish(self, raw: Any, started: float) -> LLMResponse:
        r = self.parse(raw)
        cost = self.pricing.cost(r.usage) if self.pricing else None
        return replace(r, provider=self.provider, latency_s=perf_counter() - started, cost_usd=cost)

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
        req = self._request(messages, system, tools, max_tokens, temperature, effort, json_schema)
        kwargs = self.build_kwargs(req)
        started = perf_counter()
        with provider_errors(self.sdk, self.provider):
            raw = self.send(kwargs)
        return self._finish(raw, started)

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
        req = self._request(messages, system, tools, max_tokens, temperature, effort, json_schema)
        kwargs = self.build_kwargs(req)
        started = perf_counter()
        with provider_errors(self.sdk, self.provider):
            raw = await self.asend(kwargs)
        return self._finish(raw, started)
