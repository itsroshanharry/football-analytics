from faa.llm import LLMProviderError, LLMResponse, ToolCall, Usage
from faa.llm.fake import ScriptedLLMClient
from faa.llm.metered import CostMeter, MeteredClient
from faa.llm.probe import CASES, run_probe
from faa.llm.probe.cases import (
    grade_grounded_answer,
    grade_parallel,
    grade_router,
    grade_tool_selection,
)
from faa.llm.probe.fixtures import COMPUTE_METRIC, MATCH_ID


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


def _xg(team: str) -> ToolCall:
    return ToolCall(team, "compute_metric", {"name": "xg", "match_id": MATCH_ID, "team": team})


def test_tool_spec_validate_args_uses_json_schema() -> None:
    assert COMPUTE_METRIC.validate_args({"name": "xg", "match_id": 1, "team": "Spain"}) == []
    problems = " | ".join(COMPUTE_METRIC.validate_args({"name": "speed", "match_id": "1", "x": 1}))
    assert "'team' is a required property" in problems
    assert "'speed' is not one of" in problems
    assert "is not of type 'integer'" in problems
    assert "Additional properties" in problems


def test_grade_tool_selection() -> None:
    good = ToolCall("1", "list_matches", {"team": "Spain", "opponent": "Germany"})
    assert grade_tool_selection(_r(calls=[good])).passed
    assert not grade_tool_selection(_r("Spain had 9 shots.")).passed
    bad_json = ToolCall("1", "list_matches", {}, parse_error="bad")
    assert not grade_tool_selection(_r(calls=[bad_json])).passed


def test_grade_grounded_answer() -> None:
    assert grade_grounded_answer(_r("Spain had 7 shots against Germany in 2022.")).passed
    # The score is in the list_matches result, so citing it is supported.
    assert grade_grounded_answer(_r("Spain had 7 shots in the 1-1 draw.")).passed
    g = grade_grounded_answer(_r("Spain had 7 shots, 4 on target."))
    assert not g.passed and any("HALLUCINATED" in n for n in g.notes)


def test_grade_router() -> None:
    grade = grade_router("out_of_scope")
    assert grade(_r('{"category": "out_of_scope", "reason": "no tracking"}')).passed
    assert not grade(_r('{"category": "metric", "reason": "x"}')).passed
    assert not grade(_r("[1, 2]")).passed
    assert not grade(_r("not json")).passed


def test_grade_parallel() -> None:
    assert grade_parallel(_r(calls=[_xg("Spain"), _xg("Germany")])).passed
    assert not grade_parallel(_r(calls=[_xg("Spain")])).passed


def _metered(responses: list[LLMResponse], budget: float = 1.0) -> MeteredClient:
    return MeteredClient(ScriptedLLMClient(responses), CostMeter(budget))


def test_run_probe_end_to_end() -> None:
    responses = [
        _r("OK"),
        _r(calls=[ToolCall("1", "list_matches", {"team": "Spain", "opponent": "Germany"})]),
        _r("Spain had 7 shots against Germany."),
        _r('{"category": "out_of_scope", "reason": "needs tracking data"}'),
        _r(calls=[_xg("Spain"), _xg("Germany")]),
    ]
    s = run_probe(_metered(responses))
    assert s.hard == (len(CASES) - 1, len(CASES) - 1)
    assert s.soft == (1, 1)
    assert abs(s.cost_usd - 0.005) < 1e-9
    assert s.aborted is None


def test_truncated_answer_never_passes() -> None:
    s = run_probe(_metered([_r("OK", stop="max_tokens")]), CASES[:1])
    assert not s.results[0].passed
    assert "TRUNCATED at max_tokens" in s.results[0].notes


def test_run_probe_stops_at_budget() -> None:
    s = run_probe(_metered([_r("OK"), _r("OK"), _r("OK")], budget=0.0015))
    assert len(s.results) == 2
    assert s.aborted and "budget" in s.aborted.lower()


class _Unserved:
    provider, model = "prime", "x"

    def complete(self, *a: object, **k: object) -> LLMResponse:
        raise LLMProviderError("404 no provider serves", status_code=404)

    async def acomplete(self, *a: object, **k: object) -> LLMResponse:
        return self.complete()


def test_run_probe_aborts_on_unserved_model() -> None:
    s = run_probe(MeteredClient(_Unserved(), CostMeter(1.0)))
    assert len(s.results) == 1 and s.results[0].error
    assert s.aborted and "provider error" in s.aborted
