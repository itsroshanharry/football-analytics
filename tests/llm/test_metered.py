import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from faa.llm import BudgetExceededError, LLMClient, LLMProviderError, LLMResponse, Message
from faa.llm.fake import ScriptedLLMClient
from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient


def _resp(cost: float | None = 0.004) -> LLMResponse:
    return LLMResponse(text="ok", tool_calls=[], stop_reason="end_turn", model="m", cost_usd=cost)


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_cost_meter_budget() -> None:
    m = CostMeter(budget_usd=0.01)
    m.add(_resp(0.004))
    m.add(_resp(None))
    m.check()
    m.add(_resp(0.007))
    assert (m.calls, m.unpriced_calls) == (3, 1)
    with pytest.raises(BudgetExceededError):
        m.check()


def test_metered_client_logs_and_stops_at_budget(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    client = MeteredClient(
        ScriptedLLMClient([_resp(), _resp(), _resp()]), CostMeter(0.006), JsonlRecorder(log)
    )
    assert isinstance(client, LLMClient)
    client.complete([Message("user", "a")], log={"case": "one"})
    client.complete([Message("user", "b")])
    with pytest.raises(BudgetExceededError):
        client.complete([Message("user", "c")])
    rows = _lines(log)
    assert [r["event"] for r in rows] == ["llm_call", "llm_call"]
    assert rows[0]["case"] == "one" and rows[0]["cost_usd"] == 0.004
    assert rows[0]["spec"] == "fake:fake-model" and "raw_content" not in rows[0]


class _Failing:
    provider, model = "prime", "x"

    def complete(self, *a: object, **k: object) -> LLMResponse:
        raise LLMProviderError("503 busy", status_code=503, retryable=True)

    async def acomplete(self, *a: object, **k: object) -> LLMResponse:
        return self.complete()


def test_provider_errors_are_logged_then_raised(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    client = MeteredClient(_Failing(), CostMeter(1.0), JsonlRecorder(log))
    with pytest.raises(LLMProviderError):
        client.complete([Message("user", "a")])
    (row,) = _lines(log)
    assert (row["event"], row["status_code"]) == ("llm_error", 503)
    assert client.meter.calls == 0  # an error is not an answer


def test_async_calls_respect_concurrency_cap() -> None:
    active = peak = 0

    class _Slow(ScriptedLLMClient):
        async def acomplete(self, *a: Any, **k: Any) -> LLMResponse:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return _resp()

    client = MeteredClient(_Slow([]), CostMeter(1.0), max_concurrency=2)

    async def run() -> None:
        await asyncio.gather(*(client.acomplete([Message("user", "q")]) for _ in range(6)))

    asyncio.run(run())
    assert peak == 2
    assert client.meter.calls == 6
