"""Scoring rules (faa.evals.score) on hand-written answers. No LLM, no database."""

from __future__ import annotations

from typing import Any

from faa.evals.bank import Call, Chart, Question
from faa.evals.score import answer_numbers, first_mention, score_one, summarize


def q(category: str = "metric", **expected: Any) -> Question:
    return Question.model_validate(
        {"id": "q1", "category": category, "template": "t", "question": "?",
         "expected": {"status": "answered", **expected}}
    )  # fmt: skip


def a(answer: str, status: str = "answered", **kw: Any) -> dict[str, Any]:
    return {"status": status, "answer": answer, "key_numbers": [], "evidence": [], **kw}


def test_numbers_within_display_tolerance() -> None:
    xg = q(numbers=[{"value": 3.106, "tol": 0.011}, {"value": 2.2325, "tol": 0.011}])
    assert score_one(xg, a("Argentina 3.11 xG vs France 2.23.")).correct
    assert score_one(xg, a("Argentina 3.1 vs France 2.2.")).checks["numbers"] is False  # 2.2 off
    count = q(numbers=[{"value": 231}])
    assert score_one(count, a("Spain completed 231 passes.")).correct
    assert not score_one(count, a("Spain completed 232 passes.")).correct


def test_number_words_and_small_counts() -> None:
    assert answer_numbers("He scored once, not twice.") == [2.0, 1.0]
    assert 3.0 in answer_numbers("a hat-trick")
    premise = q("false_premise", status="premise_corrected", numbers=[{"value": 1}])
    assert score_one(premise, a("Kane scored once, not twice.", "premise_corrected")).correct
    assert not score_one(premise, a("Kane scored twice.", "answered")).correct


def test_entity_is_the_first_candidate_named() -> None:
    cmp = q("comparative", entity="Argentina", candidates=["Argentina", "France"])
    assert score_one(cmp, a("Argentina pressed more (9.77 vs France 11.73).")).correct
    assert not score_one(cmp, a("France pressed more than Argentina.")).correct
    assert not score_one(cmp, a("Both pressed similarly.")).correct


def test_yes_no_questions_use_the_lead_word() -> None:
    yn = q("comparative", entity="Brazil", candidates=["Croatia", "Brazil"], yes=False)
    assert score_one(yn, a("No: Croatia 84.1% vs Brazil 87.0%.")).correct
    assert not score_one(yn, a("Yes, Croatia passed better.")).correct
    assert score_one(yn, a("Brazil were better: 87.0% to 84.1%.")).correct  # no lead word
    assert first_mention("Norway lost", "No") is None  # a word, not a prefix


def test_names_match_surnames_and_accents() -> None:
    scorers = q("lookup", entities_all=["Lionel Messi", "Ángel Di María"])
    assert score_one(scorers, a("Messi (2) and Angel Di Maria scored.")).correct
    assert not score_one(scorers, a("Messi scored twice.")).correct


def test_chart_and_tool_calls() -> None:
    chart = q("chart", chart=Chart(chart="pass_network", match_id=7, team="France"))
    ev = [{"tool": "make_chart", "arguments": {"chart": "pass_network", "match_id": 7,
                                              "team": "france"}}]  # fmt: skip
    assert score_one(chart, a("Here it is.", charts=["x.png"], evidence=ev)).correct
    assert not score_one(chart, a("Here it is.", charts=[], evidence=ev)).correct
    calls = q(numbers=[{"value": 7}], calls=[Call(tools=["compute_metric"], args={"period": 1})])
    ev2 = [{"tool": "compute_metric", "arguments": {"name": "shots", "minute_to": 45}}]
    s = score_one(calls, a("7 shots", evidence=ev2))
    assert s.correct and s.tool_calls_ok is False  # right number, wrong filter


def test_provider_errors_are_not_scored_and_summary() -> None:
    m = q(numbers=[{"value": 1}])
    items = [
        score_one(m, a("1 shot", evidence=[{"tool": "x", "arguments": {}}], latency_s=2.0,
                       cost_usd=0.002)),
        score_one(m, a("2 shots", latency_s=4.0, cost_usd=0.002)),
        score_one(m, a("rate limited", "provider_error")),
        score_one(q("out_of_scope", status="refused"), a("No tracking data.", "refused",
                                                          latency_s=1.0)),
    ]  # fmt: skip
    assert not items[2].scored
    s = summarize(items)
    assert s["scored"] == 3 and s["not_scored"]["provider_error"] == 1
    assert s["numeric_accuracy"] == 0.5 and s["refusal_accuracy"] == 1.0
    assert s["latency_p50_s"] == 2.0 and s["cost_per_question_usd"] == 0.002
    assert s["evidence_coverage"] == round(2 / 3, 4)  # "2 shots" answered with no evidence
    assert s["hallucinated_number_rate"] == 0.0
