"""Hand-computed checks for combining metric results (faa.metrics.aggregate)."""

import pytest

from faa.metrics.aggregate import differences, leader, tournament_table
from faa.metrics.core import MetricResult


def mr(metric: str, values: dict, details: dict | None = None) -> MetricResult:
    return MetricResult(metric, values, "u", {}, [], details or {})


def test_differences_per_shared_key():
    d = differences({"A": 10.0, "B": 8}, {"A": 12.5, "B": 8})
    assert d == [
        {"key": "A", "a": 10.0, "b": 12.5, "b_minus_a": 2.5, "pct_change": 25.0},
        {"key": "B", "a": 8, "b": 8, "b_minus_a": 0, "pct_change": 0.0},
    ]


def test_differences_single_keys_on_each_side():
    d = differences({"Argentina": 9.77}, {"France": 11.73})
    assert d == [
        {"a_key": "Argentina", "b_key": "France", "a": 9.77, "b": 11.73, "b_minus_a": 1.96,
         "pct_change": 20.1}
    ]  # fmt: skip


def test_differences_skip_missing_and_zero_base():
    assert differences({"A": None}, {"A": 3}) == []
    assert differences({"A": 0}, {"A": 3})[0]["pct_change"] is None


def test_leader_reads_ppda_the_right_way():
    assert leader("ppda", {"Argentina": 9.77, "France": 11.73}) == {
        "highest": "France",
        "lowest": "Argentina",
        "most_intense_press": "Argentina",
    }
    assert leader("shots", {"A": 3, "B": 3}) is None  # a tie has no leader
    assert leader("shots", {"A": 3}) is None


def test_summed_metric_totals_and_per_match():
    rows = tournament_table("goals", [mr("goals", {"A": 2, "B": 1}), mr("goals", {"A": 1, "C": 4})])
    assert rows == [
        {"key": "C", "matches": 1, "value": 4, "per_match": 4.0, "rank": 1},
        {"key": "A", "matches": 2, "value": 3, "per_match": 1.5, "rank": 2},
        {"key": "B", "matches": 1, "value": 1, "per_match": 1.0, "rank": 3},
    ]


def test_ppda_pools_counts_and_ranks_lowest_first():
    m1 = mr(
        "ppda", {"A": 10.0}, {"counts": {"A": {"opponent_passes": 100, "defensive_actions": 10}}}
    )
    m2 = mr("ppda", {"A": 5.0, "B": 8.0}, {"counts": {
        "A": {"opponent_passes": 50, "defensive_actions": 10},
        "B": {"opponent_passes": 80, "defensive_actions": 10},
    }})  # fmt: skip
    rows = tournament_table("ppda", [m1, m2])
    # A: (100 + 50) / (10 + 10) = 7.5; B: 80 / 10 = 8.0. Lower PPDA ranks first.
    assert [(r["key"], r["value"], r["rank"]) for r in rows] == [("A", 7.5, 1), ("B", 8.0, 2)]


def test_ppda_pooling_differs_from_mean_of_ratios():
    m1 = mr("ppda", {"A": 2.0}, {"counts": {"A": {"opponent_passes": 20, "defensive_actions": 10}}})
    m2 = mr(
        "ppda", {"A": 10.0}, {"counts": {"A": {"opponent_passes": 100, "defensive_actions": 10}}}
    )
    assert tournament_table("ppda", [m1, m2])[0]["value"] == 6.0  # 120 / 20
    m3 = mr("ppda", {"A": 10.0}, {"counts": {"A": {"opponent_passes": 10, "defensive_actions": 1}}})
    assert tournament_table("ppda", [m1, m3])[0]["value"] == 2.73  # 30 / 11, not mean 6.0


def test_pass_completion_pools_from_passes_results():
    p1 = mr("passes", {"A": 100}, {"completed": {"A": 90}})
    p2 = mr("passes", {"A": 300}, {"completed": {"A": 210}})
    assert tournament_table("pass_completion", [p1, p2])[0]["value"] == 75.0  # 300 / 400


def test_counterpress_regains_pool():
    r1 = mr("counterpress_regains", {"A": 50.0}, {"losses": {"A": 2}, "regains": {"A": 1}})
    r2 = mr("counterpress_regains", {"A": 0.0}, {"losses": {"A": 8}, "regains": {"A": 0}})
    assert tournament_table("counterpress_regains", [r1, r2])[0]["value"] == 10.0


def test_possession_is_a_mean_of_matches():
    rows = tournament_table(
        "possession_share",
        [mr("possession_share", {"A": 60.0}), mr("possession_share", {"A": 41.0})],
    )
    assert rows[0]["value"] == 50.5


def test_unsupported_metric_raises():
    with pytest.raises(ValueError):
        tournament_table("pass_network", [])


def test_window_minutes_and_per_90():
    import polars as pl

    from faa.metrics.aggregate import per_90, window_minutes
    from faa.metrics.core import EventFilter

    ev = pl.DataFrame({"match_id": [1] * 4, "period": [1, 1, 2, 2], "minute": [0, 44, 45, 94]})
    assert window_minutes(ev, EventFilter(1)) == 95
    assert window_minutes(ev, EventFilter(1, period=1)) == 45
    assert window_minutes(ev, EventFilter(1, minute_from=60)) == 35  # 60..94
    assert window_minutes(ev, EventFilter(1, minute_from=200)) == 0
    assert per_90({"A": 30, "B": None}, 45) == {"A": 60.0, "B": None}
