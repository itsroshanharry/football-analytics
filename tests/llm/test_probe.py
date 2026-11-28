from faa.llm import LLMProviderError, LLMResponse, ToolCall, Usage
from faa.llm.fake import ScriptedLLMClient
from faa.llm.probe import (
    COMPUTE_METRIC,
    build_cases,
    extract_numbers,
    grade_grounded_answer,
    grade_parallel,
    grade_router,
    grade_tool_selection,
    run_probe,
    unsupported_numbers,
    validate_args,
)
from faa.llm.runlog import CostMeter


def _r(
    text: str = "", calls: list[ToolCall] | None = None, stop: str = "end_turn", cost: float = 0.001
) -> LLMResponse:
    return LLMResponse(
        text=text,
        tool_calls=calls or [],
        stop_reason=stop,  # type: ignore[arg-type]
        model="m",
        usage=Usage(10, 5),
        cost_usd=cost,
    )


def test_extract_numbers_ignores_ids_and_normalises() -> None:
    assert extract_numbers("Spain had 7.0 shots and 0.85 xG in 2022 (id ab12-3c)") == {
        "7",
        "0.85",
        "2022",
    }


def test_unsupported_numbers() -> None:
    assert unsupported_numbers("They had 7 shots, 3 on target", '{"value": 7}') == {"3"}


def test_validate_args() -> None:
    assert validate_args(COMPUTE_METRIC, {"name": "xg", "match_id": 1, "team": "Spain"}) == []
    problems = validate_args(COMPUTE_METRIC, {"name": "speed", "match_id": "1", "extra": 1})
    assert any("missing 'team'" in p for p in problems)
    assert any("not in enum" in p for p in problems)
    assert any("should be integer" in p for p in problems)
    assert any("unknown 'extra'" in p for p in problems)


def test_grade_tool_selection() -> None:
    good = ToolCall("1", "list_matches", {"team": "Spain", "opponent": "Germany"})
    assert grade_tool_selection(_r(calls=[good])).passed
    assert not grade_tool_selection(_r("Spain had 9 shots.")).passed
    bad_json = ToolCall("1", "list_matches", {}, parse_error="bad")
    assert not grade_tool_selection(_r(calls=[bad_json])).passed


def test_grade_grounded_answer_catches_hallucinated_numbers() -> None:
    assert grade_grounded_answer(_r("Spain had 7 shots against Germany in 2022.")).passed
    # The score came from the list_matches tool result, so it is supported.
    assert grade_grounded_answer(_r("Spain had 7 shots in the 1-1 draw.")).passed
    g = grade_grounded_answer(_r("Spain had 7 shots, 4 on target."))
    assert not g.passed and any("HALLUCINATED" in n for n in g.notes)
    assert not grade_grounded_answer(_r("Spain had 7 shots.", stop="max_tokens")).passed


def test_grade_router() -> None:
    grade = grade_router("out_of_scope")
    assert grade(_r('{"category": "out_of_scope", "reason": "no tracking"}')).passed
    assert not grade(_r('{"category": "metric", "reason": "x"}')).passed
    assert not grade(_r("not json")).passed


def test_grade_parallel() -> None:
    calls = [
        ToolCall("1", "compute_metric", {"name": "xg", "match_id": 3857258, "team": "Spain"}),
        ToolCall("2", "compute_metric", {"name": "xg", "match_id": 3857258, "team": "Germany"}),
    ]
    assert grade_parallel(_r(calls=calls)).passed
    assert not grade_parallel(_r(calls=calls[:1])).passed


def test_run_probe_end_to_end_with_scripted_client() -> None:
    cases = build_cases()
    responses = [
        _r("OK"),
        _r(calls=[ToolCall("1", "list_matches", {"team": "Spain", "opponent": "Germany"})]),
        _r("Spain had 7 shots against Germany."),
        _r('{"category": "out_of_scope", "reason": "needs tracking data"}'),
        _r(
            calls=[
                ToolCall(
                    "1", "compute_metric", {"name": "xg", "match_id": 3857258, "team": "Spain"}
                ),
                ToolCall(
                    "2", "compute_metric", {"name": "xg", "match_id": 3857258, "team": "Germany"}
                ),
            ]
        ),
    ]
    meter = CostMeter(budget_usd=1.0)
    s = run_probe(ScriptedLLMClient(responses), "fake:m", meter=meter, cases=cases)
    assert s.passed == s.hard_total == len(cases) - 1
    assert (s.soft_passed, s.soft_total) == (1, 1)
    assert abs(s.cost_usd - 0.005) < 1e-9
    assert s.aborted is None


def test_run_probe_stops_at_budget() -> None:
    meter = CostMeter(budget_usd=0.0015)
    client = ScriptedLLMClient([_r("OK"), _r("OK"), _r("OK")])
    s = run_probe(client, "fake:m", meter=meter)
    assert len(s.results) == 2
    assert s.aborted and "budget" in s.aborted.lower()


class _Unserved:
    provider = "prime"
    model = "x"

    def complete(self, *a: object, **k: object) -> LLMResponse:
        raise LLMProviderError("404 no provider serves", status_code=404)


def test_run_probe_aborts_on_unserved_model() -> None:
    s = run_probe(_Unserved(), "prime:x", meter=CostMeter(1.0))
    assert len(s.results) == 1 and s.errors == 1
    assert s.aborted and "provider error" in s.aborted
