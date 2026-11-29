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

- PPDA N: S passes at x<=72 = {30, 60, 20} = 3. N actions at x>=48 = {tackle 50,
  interception 85} = 2 (the foul at x=40 is outside the zone). 3/2 = 1.5.
- PPDA S: S made no defensive action, so None.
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


def test_counterpress_regains_event_based() -> None:
    """Losses and regains, hand-computed (t = seconds, period 1):
    N incomplete pass t=10 -> S pass t=11 -> N ball recovery t=13: regained (3 s).
    N dispossessed t=30 -> S pass t=31 -> N pass t=40: not regained (10 s).
    S miscontrol t=50 -> N interception t=52 -> S pass t=60: not regained (10 s).
    N pass out of play t=70: not an open-play loss.
    So N 1/2 = 50%, S 0/1 = 0%."""
    incomplete = {"pass": {"outcome": {"name": "Incomplete"}}}
    out = {"pass": {"outcome": {"name": "Out"}}}
    evs = [
        ev("Pass", HOME, 1, 10, 50, **incomplete),
        ev("Pass", AWAY, 2, 11, 40, **{"pass": {}}),
        ev("Ball Recovery", HOME, 3, 13, 60),
        ev("Dispossessed", HOME, 3, 30, 70),
        ev("Pass", AWAY, 4, 31, 50, **{"pass": {}}),
        ev("Pass", HOME, 5, 40, 30, **{"pass": {}}),
        ev("Miscontrol", AWAY, 6, 50, 40),
        ev("Interception", HOME, 7, 52, 80, interception={"outcome": {"name": "Won"}}),
        ev("Pass", AWAY, 8, 60, 20, **{"pass": {}}),
        ev("Pass", HOME, 9, 70, 50, **out),
    ]
    r = pressing.counterpress_regains(frame(evs), EventFilter())
    assert r.details["losses"] == {N: 2, S: 1}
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


def test_high_turnovers_event_based(df) -> None:  # type: ignore[no-untyped-def]
    """In the main fixture N's interception at x=85 has no recorded outcome, so it is not
    a won ball. Add a won interception at x=85 in possession 3, followed by the shot."""
    won = ev("Interception", HOME, 3, 14, 85, interception={"outcome": {"name": "Won"}})
    events = _events()
    events.insert(5, won)
    r = pressing.high_turnovers(frame(events, {"shot-1": 0.2}), EventFilter())
    assert r.values == {N: 1, S: 0}
    assert r.details["ending_in_shot"] == {N: 1, S: 0}
    low = ev("Ball Recovery", AWAY, 6, 75, 30)  # S win at x=30: not high
    r2 = pressing.high_turnovers(frame([*events, low], {"shot-1": 0.2}), EventFilter())
    assert r2.values == {N: 1, S: 0}
