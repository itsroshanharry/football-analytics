"""Basic stats against hand-computed values on an invented 12-event match.

Northland (home) vs Southland (away):
- Northland: 4 passes (3 complete), 2 shots (1 goal at 0.6 xG, 1 saved at 0.1), 1 penalty
  goal at 0.8 in minute 80.
- Southland: 2 passes (1 complete), 1 shot (off target, 0.05), 1 "Own Goal For".
"""

import pytest

from faa.metrics import basic
from faa.metrics.core import EventFilter
from tests.fixtures import AWAY, event, shot
from tests.metrics.helpers import frame

N, S = "Northland", "Southland"


def _match() -> list[dict]:
    p = "pass"
    evs = [
        event(1, "Pass", minute=1, location=[50.0, 40.0], **{p: {"end_location": [60.0, 40.0]}}),
        event(2, "Pass", minute=2, location=[60.0, 40.0], **{p: {"end_location": [70.0, 40.0]}}),
        event(
            3, "Pass", minute=3, location=[70.0, 40.0], **{p: {"outcome": {"name": "Incomplete"}}}
        ),
        {**shot(4, [110.0, 40.0], outcome="Goal"), "minute": 10},
        event(5, "Pass", team=AWAY, minute=12, location=[40.0, 40.0], **{p: {}}),
        event(
            6,
            "Pass",
            team=AWAY,
            minute=13,
            location=[45.0, 40.0],
            **{p: {"outcome": {"name": "Out"}}},
        ),
        {**shot(7, [100.0, 30.0], outcome="Off T"), "team": AWAY, "minute": 20},
        event(8, "Pass", minute=46, period=2, location=[30.0, 40.0], **{p: {}}),
        {**shot(9, [105.0, 45.0], outcome="Saved"), "minute": 50, "period": 2},
        {**shot(10, [108.0, 40.0], outcome="Goal", shot_type="Penalty"), "minute": 80, "period": 2},
        event(11, "Own Goal For", team=AWAY, minute=85, period=2),
        {**shot(12, [110.0, 40.0], outcome="Goal"), "minute": 120, "period": 5},  # shootout
    ]
    return evs


XG = {"ev-0004": 0.6, "ev-0007": 0.05, "ev-0009": 0.1, "ev-0010": 0.8, "ev-0012": 0.9}


@pytest.fixture
def df():  # type: ignore[no-untyped-def]
    return frame(_match(), XG)


def test_shots_exclude_shootout(df) -> None:  # type: ignore[no-untyped-def]
    r = basic.shots(df, EventFilter())
    assert r.values == {N: 3, S: 1}
    assert "ev-0012" not in r.event_ids


def test_shots_on_target_and_filters(df) -> None:  # type: ignore[no-untyped-def]
    assert basic.shots_on_target(df, EventFilter()).values == {N: 3, S: 0}
    assert basic.shots(df, EventFilter(team=N, period=2)).values == {N: 2}
    assert basic.shots(df, EventFilter(minute_from=0, minute_to=30)).values == {N: 1, S: 1}


def test_on_target_uses_exact_statsbomb_spellings() -> None:
    evs = [
        shot(1, [110.0, 40.0], outcome="Saved to Post"),
        shot(2, [110.0, 40.0], outcome="Saved Off Target"),
        shot(3, [110.0, 40.0], outcome="Post"),
    ]
    assert basic.shots_on_target(frame(evs), EventFilter()).values == {N: 1}


def test_goals_include_own_goals(df) -> None:  # type: ignore[no-untyped-def]
    r = basic.goals(df, EventFilter())
    assert r.values == {N: 2, S: 1}
    assert r.details["own_goals_included"] == 1


def test_xg_model_and_non_penalty(df) -> None:  # type: ignore[no-untyped-def]
    r = basic.xg(df, EventFilter())
    assert r.values == {N: pytest.approx(1.5), S: pytest.approx(0.05)}
    assert r.details["non_penalty_xg"] == {N: pytest.approx(0.7), S: pytest.approx(0.05)}
    assert set(r.event_ids) == {"ev-0004", "ev-0007", "ev-0009", "ev-0010"}


def test_xg_statsbomb_source(df) -> None:  # type: ignore[no-untyped-def]
    # Fixture shots carry statsbomb_xg = 0.1 each.
    assert basic.xg(df, EventFilter(team=N), source="statsbomb").values == {N: pytest.approx(0.3)}


def test_xg_timeline_cumulative(df) -> None:  # type: ignore[no-untyped-def]
    r = basic.xg_timeline(df, EventFilter(team=N))
    assert [p["cumulative_xg"] for p in r.details["points"]] == pytest.approx([0.6, 0.7, 1.5])
    assert [p["goal"] for p in r.details["points"]] == [True, False, True]
    assert r.values == {N: pytest.approx(1.5)}


def test_passes_and_completion(df) -> None:  # type: ignore[no-untyped-def]
    r = basic.passes(df, EventFilter())
    assert r.values == {N: 4, S: 2}
    assert r.details["completed"] == {N: 3, S: 1}
    assert basic.pass_completion(df, EventFilter()).values == {N: 75.0, S: 50.0}


def test_possession_share_is_pass_share(df) -> None:  # type: ignore[no-untyped-def]
    assert basic.possession_share(df, EventFilter()).values == {N: 66.7, S: 33.3}
    assert basic.possession_share(df, EventFilter(team=S)).values == {S: 33.3}


def test_empty_window_gives_zero_not_missing(df) -> None:  # type: ignore[no-untyped-def]
    assert basic.shots(df, EventFilter(minute_from=200)).values == {N: 0, S: 0}
    assert basic.pass_completion(df, EventFilter(minute_from=200)).values == {N: None, S: None}
