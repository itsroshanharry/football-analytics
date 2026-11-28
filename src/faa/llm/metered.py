"""Budgeted, logged LLM calls.

`MeteredClient` wraps any `LLMClient`, so no caller can forget the cost rules
(docs/LLM_PROVIDERS.md):
- the budget is checked before every call, and the measured cost added after it;
- every call and every provider error is appended to a JSONL log as it happens,
  so a crash keeps the record of what was already paid for;
- concurrent async calls are capped (FAA_LLM_MAX_CONCURRENCY).
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from faa.llm.base import LLMClient
from faa.llm.types import BudgetExceededError, LLMProviderError, LLMResponse, Message


@dataclass
class CostMeter:
    """Running spend for one run, with a hard budget.

    With concurrent calls, spend can pass the budget by at most the calls already in
    flight when it is reached.
    """

    budget_usd: float
    spent_usd: float = 0.0
    calls: int = 0
    unpriced_calls: int = 0  # responses from a model with no known price
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def check(self) -> None:
        if self.spent_usd >= self.budget_usd:
            raise BudgetExceededError(
                f"Run budget ${self.budget_usd:.4f} reached (spent ${self.spent_usd:.4f})"
            )

    def add(self, response: LLMResponse) -> None:
        with self._lock:
            self.calls += 1
            if response.cost_usd is None:
                self.unpriced_calls += 1
            else:
                self.spent_usd += response.cost_usd


class JsonlRecorder:
    """Appends one JSON object per line and flushes immediately (thread-safe)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, record: Mapping[str, Any]) -> None:
        row = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **record}
        line = json.dumps(row, ensure_ascii=False, default=str)
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def call_record(r: LLMResponse) -> dict[str, Any]:
    """What to log for a response: everything except the raw provider blocks."""
    rec = asdict(r)
    rec.pop("raw_content")
    rec["truncated"] = r.truncated
    return rec


class MeteredClient:
    def __init__(
        self,
        inner: LLMClient,
        meter: CostMeter,
        recorder: JsonlRecorder | None = None,
        max_concurrency: int = 8,
    ) -> None:
        self.inner = inner
        self.meter = meter
        self.recorder = recorder
        self._slots = asyncio.Semaphore(max_concurrency)

    @property
    def provider(self) -> str:
        return self.inner.provider

    @property
    def model(self) -> str:
        return self.inner.model

    def _log(self, event: str, log: Mapping[str, Any] | None, body: Mapping[str, Any]) -> None:
        if self.recorder:
            spec = f"{self.provider}:{self.model}"
            self.recorder.write({"event": event, "spec": spec, **(log or {}), **body})

    def _done(self, r: LLMResponse, log: Mapping[str, Any] | None) -> LLMResponse:
        self.meter.add(r)
        self._log("llm_call", log, call_record(r))
        return r

    def _failed(self, e: LLMProviderError, log: Mapping[str, Any] | None) -> None:
        self._log("llm_error", log, {"error": str(e), "status_code": e.status_code})

    def complete(
        self, messages: Sequence[Message], *, log: Mapping[str, Any] | None = None, **kwargs: Any
    ) -> LLMResponse:
        """`log` adds context fields (e.g. case or question id) to the JSONL record."""
        self.meter.check()
        try:
            r = self.inner.complete(messages, **kwargs)
        except LLMProviderError as e:
            self._failed(e, log)
            raise
        return self._done(r, log)

    async def acomplete(
        self, messages: Sequence[Message], *, log: Mapping[str, Any] | None = None, **kwargs: Any
    ) -> LLMResponse:
        async with self._slots:
            self.meter.check()
            try:
                r = await self.inner.acomplete(messages, **kwargs)
            except LLMProviderError as e:
                self._failed(e, log)
                raise
            return self._done(r, log)
