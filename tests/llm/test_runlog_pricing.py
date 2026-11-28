import json
from pathlib import Path

import pytest

from faa.llm import BudgetExceededError, LLMResponse, Usage
from faa.llm.pricing import ModelPricing, parse_catalog
from faa.llm.runlog import CostMeter, JsonlRecorder, response_record


def _resp(cost: float | None) -> LLMResponse:
    return LLMResponse(text="", tool_calls=[], stop_reason="end_turn", model="m", cost_usd=cost)


def test_pricing_cost() -> None:
    p = ModelPricing(input_per_mtok=1.0, output_per_mtok=2.0, cache_read_per_mtok=0.1)
    u = Usage(input_tokens=1_000_000, output_tokens=500_000, cache_read_input_tokens=1_000_000)
    assert p.cost(u) == pytest.approx(1.0 + 1.0 + 0.1)
    # No cache price -> cache reads billed at the input price.
    assert ModelPricing(1.0, 2.0).cost(Usage(cache_read_input_tokens=1_000_000)) == 1.0


def test_parse_catalog_prime_shape() -> None:
    payload = {
        "data": [
            {
                "id": "openai/gpt-oss-120b",
                "serving": "hosted",
                "pricing": {"input_usd_per_mtok": 0.35, "output_usd_per_mtok": 0.75},
                "specs": {"supports_reasoning": True, "modalities": {"output": ["text"]}},
                "context_window": 131072,
                "supported_parameters": ["tools", "response_format"],
            },
            {"id": "x/no-price", "supported_parameters": []},
        ]
    }
    a, b = parse_catalog(payload)
    assert a.pricing == ModelPricing(0.35, 0.75)
    assert (a.serving, a.supports_tools, a.supports_json, a.supports_reasoning) == (
        "hosted",
        True,
        True,
        True,
    )
    assert b.pricing is None and not b.supports_tools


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
