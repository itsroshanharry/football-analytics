import json
from pathlib import Path

import pytest

from faa.llm import BudgetExceededError, LLMResponse
from faa.llm.runlog import CostMeter, JsonlRecorder, response_record


def _resp(cost: float | None) -> LLMResponse:
    return LLMResponse(text="", tool_calls=[], stop_reason="end_turn", model="m", cost_usd=cost)


def test_cost_meter_budget() -> None:
    m = CostMeter(budget_usd=0.01)
    m.check()
    m.add(_resp(0.004))
    m.add(_resp(None))
    m.check()
    m.add(_resp(0.007))
    assert m.calls == 3 and m.unpriced_calls == 1
    with pytest.raises(BudgetExceededError):
        m.check()


def test_jsonl_recorder_appends_and_flushes(tmp_path: Path) -> None:
    rec = JsonlRecorder(tmp_path / "sub" / "log.jsonl")
    rec.write({"case": "a", **response_record(_resp(0.001))})
    rec.write({"case": "b", "path": tmp_path})
    lines = (tmp_path / "sub" / "log.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["case"] for x in lines] == ["a", "b"]
    assert json.loads(lines[0])["cost_usd"] == 0.001
    assert "ts" in json.loads(lines[1])
