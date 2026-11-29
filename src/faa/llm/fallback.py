"""Model fallback: if the primary model's provider fails (rate limit, outage, unserved
model), the call goes to the next model in the chain.

After a switch the client stays on the fallback for `cooldown_s`, so later calls don't
wait through the failing model's retries again; then it tries the primary once more.
Each response carries the model that actually answered (`LLMResponse.model`), and the
metered log records it, so a fallback is always visible.

The app uses this; probes and evals don't, because they measure one specific model.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

from faa.llm.base import LLMClient
from faa.llm.types import LLMProviderError, LLMResponse, Message

# Errors another model may not have. Bad requests and bad keys (400/401/403) are not
# retried elsewhere: they would fail the same way on the next model.
FALLBACK_STATUS = frozenset({404, 408, 409, 429, 500, 502, 503, 504, 529})


def should_fall_back(e: LLMProviderError) -> bool:
    return e.retryable or e.status_code is None or e.status_code in FALLBACK_STATUS


class FallbackClient:
    def __init__(
        self,
        clients: Sequence[LLMClient],
        *,
        cooldown_s: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not clients:
            raise ValueError("FallbackClient needs at least one client")
        self.clients = list(clients)
        self.cooldown_s, self._clock = cooldown_s, clock
        self._active, self._since = 0, 0.0
        self.switches: list[str] = []  # "<from> -> <to>: <error>", for traces

    @property
    def _current(self) -> LLMClient:
        return self.clients[self._start()]

    @property
    def provider(self) -> str:
        return self._current.provider

    @property
    def model(self) -> str:
        return self._current.model

    def _start(self) -> int:
        if self._active and self._clock() - self._since >= self.cooldown_s:
            self._active = 0  # cooldown over: try the primary again
        return self._active

    def _fail(self, i: int, e: LLMProviderError) -> None:
        if i + 1 >= len(self.clients) or not should_fall_back(e):
            raise e
        a, b = self.clients[i], self.clients[i + 1]
        self.switches.append(f"{a.provider}:{a.model} -> {b.provider}:{b.model}: {e}")
        self._active, self._since = i + 1, self._clock()

    def complete(self, messages: Sequence[Message], **kwargs: Any) -> LLMResponse:
        i = self._start()
        while True:
            try:
                return self.clients[i].complete(messages, **kwargs)
            except LLMProviderError as e:
                self._fail(i, e)
                i += 1

    async def acomplete(self, messages: Sequence[Message], **kwargs: Any) -> LLMResponse:
        i = self._start()
        while True:
            try:
                return await self.clients[i].acomplete(messages, **kwargs)
            except LLMProviderError as e:
                self._fail(i, e)
                i += 1
