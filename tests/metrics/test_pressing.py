"""Pressing metrics on an invented 6-possession sequence (hand-computed).

t = seconds into period 1. N = Northland, S = Southland.

| poss | team | t  | pattern       | events                                               |
|------|------|----|---------------|------------------------------------------------------|
| 1    | N    | 0  | Regular Play  | N pass x=50, N pass x=60                             |
| 2    | S    | 10 | Regular Play  | S pass x=30; N pressure x=90 (counterpress)          |
| 3    | N    | 13 | Regular Play  | N interception x=85 (first event), N shot (xg 0.2)   |
| 4    | S    | 40 | Regular Play  | S pass x=60, S pass x=80; N tackle x=50; N foul x=40 |
| 5    | N    | 50 | Regular Play  | N pass x=30                                          |
| 6    | S    | 70 | From Throw In | S pass x=20                                          |

- Open-play losses: N loses at 10 (regained at 13: yes) and at 40 (next N at 50: no).
  S loses at 13 (next S at 40: no) and at 50 (next S at 70: no). 5->6 is a throw-in,
  so not a loss. N 1/2 = 50%, S 0/2 = 0%.
- PPDA N: S passes at x<=72 = {30, 60, 20} = 3. N actions at x>=48 = {tackle 50,
  interception 85} = 2 (the foul at x=40 is outside the zone). 3/2 = 1.5.
- PPDA S: S made no defensive action, so None.
- High turnovers: possession 3 only (starts at x=85 after S), and it ended in a shot.
"""

from typing import Any

import pytest

from faa.metrics import pressing
from faa.metrics.core import EventFilter
from faa.metrics.possessions import build_possessions
from tests.fixtures import AWAY, HOME, event
from tests.metrics.helpers import frame

N, S = "Northland", "Southland"
_i = iter(range(1, 100))


def ev(
    type_: str,
    team: dict[str, Any],
    poss: int,
    t: int,
    x: float,
    pattern: str = "Regular Play",
    **extra: Any,
) -> dict[str, Any]:
    owner = HOME if poss % 2 else AWAY
    e = event(
        next(_i),
        type_,
        team=team,
        possession=poss,
        minute=t // 60,
        second=t % 60,
        location=[x, 40.0],
        play_pattern=pattern,
        **extra,
    )
    e["possession_team"] = owner
    return e


def _events() -> list[dict[str, Any]]:
    return [
        ev("Pass", HOME, 1, 0, 50, **{"pass": {}}),
        ev("Pass", HOME, 1, 5, 60, **{"pass": {}}),
        ev("Pass", AWAY, 2, 10, 30, **{"pass": {}}),
        ev("Pressure", HOME, 2, 11, 90, counterpress=True),
        ev("Interception", HOME, 3, 13, 85),
        ev(
            "Shot",
            HOME,
            3,
            20,
            110,
            eid="shot-1",
            shot={"outcome": {"name": "Off T"}, "type": {"name": "Open Play"}},
        ),
        ev("Pass", AWAY, 4, 40, 60, **{"pass": {}}),
        ev("Pass", AWAY, 4, 42, 80, **{"pass": {}}),
        ev("Duel", HOME, 4, 44, 50, duel={"type": {"name": "Tackle"}}),
        ev("Foul Committed", HOME, 4, 45, 40),
        ev("Pass", HOME, 5, 50, 30, **{"pass": {}}),
        ev("Pass", AWAY, 6, 70, 20, pattern="From Throw In", **{"pass": {}}),
    ]


@pytest.fixture
def df():  # type: ignore[no-untyped-def]
    return frame(_events(), {"shot-1": 0.2})


def test_possessions(df) -> None:  # type: ignore[no-untyped-def]
    pos = build_possessions(df)
    assert pos["possession"].to_list() == [1, 2, 3, 4, 5, 6]
    assert pos["team"].to_list() == [N, S, N, S, N, S]
    p3 = pos.row(2, named=True)
    assert (p3["start_type"], p3["start_x"], p3["shots"], p3["xg"]) == (
        "Interception",
        85.0,
        1,
        0.2,
    )
    assert pos["start_seconds"].to_list() == [0, 10, 13, 40, 50, 70]


def test_counterpress_regains(df) -> None:  # type: ignore[no-untyped-def]
    r = pressing.counterpress_regains(df, EventFilter())
    assert r.details["losses"] == {N: 2, S: 2}
    assert r.details["regains"] == {N: 1, S: 0}
    assert r.values == {N: 50.0, S: 0.0}
    assert len(r.event_ids) == 1


def test_ppda(df) -> None:  # type: ignore[no-untyped-def]
    r = pressing.ppda(df, EventFilter())
    assert r.details["counts"][N] == {"opponent_passes": 3, "defensive_actions": 2}
    assert r.values[N] == 1.5
    assert r.values[S] is None  # no defensive action by Southland


def test_pressures(df) -> None:  # type: ignore[no-untyped-def]
    r = pressing.pressures(df, EventFilter())
    assert r.values == {N: 1, S: 0}
    assert r.details["by_third"][N]["final_third"] == 1
    assert r.details["counterpressures"] == {N: 1, S: 0}


def test_high_turnovers(df) -> None:  # type: ignore[no-untyped-def]
    r = pressing.high_turnovers(df, EventFilter())
    assert r.values == {N: 1, S: 0}
    assert r.details["ending_in_shot"] == {N: 1, S: 0}
    assert pressing.high_turnovers(df, EventFilter(minute_from=1)).values == {N: 0, S: 0}
