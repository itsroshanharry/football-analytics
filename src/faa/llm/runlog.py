"""Cost meter with a hard budget, and an append-only JSONL recorder.

Used by the model probe now, and by the eval runner and report batch later:
- every result is written the moment it arrives, so a crash keeps what was paid for;
- measured spend is summed from each response's own usage, and the run stops once
  the budget is reached.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from faa.llm.types import BudgetExceededError, LLMResponse


@dataclass
class CostMeter:
    budget_usd: float
    spent_usd: float = 0.0
    calls: int = 0
    unpriced_calls: int = 0  # responses whose model has no known price
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def check(self) -> None:
        """Call before each request. Raises once the budget is used up."""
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

    @property
    def remaining_usd(self) -> float:
        return max(self.budget_usd - self.spent_usd, 0.0)


def _jsonable(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return {k: _jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, str | int | float | bool) or obj is None:
        return obj
    return repr(obj)


class JsonlRecorder:
    """Append one JSON object per line and flush immediately (thread-safe)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> None:
        row = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **_jsonable(record)}
        line = json.dumps(row, ensure_ascii=False)
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()


def response_record(response: LLMResponse) -> dict[str, Any]:
    """The fields of a response worth logging (no raw provider blocks)."""
    return {
        "provider": response.provider,
        "model": response.model,
        "stop_reason": response.stop_reason,
        "raw_stop_reason": response.raw_stop_reason,
        "truncated": response.truncated,
        "latency_s": None if response.latency_s is None else round(response.latency_s, 3),
        "cost_usd": response.cost_usd,
        "usage": asdict(response.usage),
        "text": response.text,
        "tool_calls": [asdict(tc) for tc in response.tool_calls],
    }
