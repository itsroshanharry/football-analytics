"""The eval gate: flips against the baseline and acceptance thresholds (faa.evals.gate)."""

from __future__ import annotations

from faa.evals.gate import FULL_RUN_MIN, MAX_FLIPS, baseline_record, check
from faa.evals.score import Scored, summarize


def _s(qid: str, correct: bool, cat: str = "metric", latency: float = 5.0) -> Scored:
    return Scored(id=qid, category=cat, template=cat, status="answered",
                  expected_status="answered", scored=True, correct=correct, latency_s=latency,
                  cost_usd=0.002, numbers_in_answer=1)  # fmt: skip


def _baseline(items: list[Scored]) -> dict:
    return baseline_record({"bank": "b", "git": "abc"}, items, summarize(items))


def test_subset_passes_with_few_flips_and_fails_with_many() -> None:
    base = _baseline([_s(f"q{i}", True) for i in range(60)])
    few = [_s(f"q{i}", i >= MAX_FLIPS) for i in range(60)]  # exactly MAX_FLIPS wrong
    r = check(few, summarize(few), base)
    assert not r.full and r.ok and len(r.flips) == MAX_FLIPS
    many = [_s(f"q{i}", i > MAX_FLIPS) for i in range(60)]
    r = check(many, summarize(many), base)
    assert not r.ok and len(r.flips) == MAX_FLIPS + 1


def test_subset_skips_rate_targets_but_holds_hard_limits() -> None:
    base = _baseline([_s(f"q{i}", False) for i in range(60)])
    # 50% numeric accuracy would fail the full-run target, but rates are full-only.
    items = [_s(f"q{i}", i % 2 == 0) for i in range(60)]
    assert check(items, summarize(items), base).ok
    slow = [_s(f"q{i}", True, latency=30.0) for i in range(60)]
    r = check(slow, summarize(slow), base)
    assert not r.ok and any("latency_p95_non_chart_s" in f for f in r.failures)
    invented = [_s(f"q{i}", True) for i in range(60)]
    invented[0].unsupported_in_answer = 1
    r = check(invented, summarize(invented), base)
    assert any("hallucinated_number_rate" in f for f in r.failures)


def test_full_run_checks_rates_and_category_drops() -> None:
    n = FULL_RUN_MIN
    base = _baseline([_s(f"q{i}", True, cat="metric" if i % 2 else "lookup") for i in range(n)])
    # Lookups lose 10 of 150 (6.7 points): a category drop, and 96.7% numeric accuracy.
    cand = [_s(f"q{i}", not (i % 2 == 0 and i < 20), cat="metric" if i % 2 else "lookup")
            for i in range(n)]  # fmt: skip
    r = check(cand, summarize(cand), base)
    assert r.full and not r.ok
    assert any(f.startswith("lookup:") for f in r.failures)
    assert any("numeric_accuracy" in p for p in r.passes)  # 0.9667 >= 0.95


def test_no_overlap_with_the_baseline_fails() -> None:
    r = check([_s("new", True)], summarize([_s("new", True)]), _baseline([_s("old", True)]))
    assert not r.ok and "no questions in common" in r.failures[0]


def test_baseline_record_keeps_ids_and_booleans_only() -> None:
    rec = _baseline([_s("q1", True), _s("q2", False)])
    assert rec["per_question"] == {"q1": True, "q2": False} and rec["git"] == "abc"


def test_ci_projects_cost_from_the_baseline_of_the_same_model(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """CI has no logs, so the run projects from the committed baseline; never from
    another model's (regression: the first gate run stopped at the projection)."""
    import json

    from faa.evals.cli import baseline_cost

    path = tmp_path / "baseline.json"
    assert baseline_cost("prime:a", path) == (None, 0)
    path.write_text(json.dumps({"model": "prime:a", "cost_per_question_usd": 0.0016,
                                "scored": 356}), encoding="utf-8")  # fmt: skip
    assert baseline_cost("prime:a", path) == (0.0016, 356)
    assert baseline_cost("prime:b", path) == (None, 0)
