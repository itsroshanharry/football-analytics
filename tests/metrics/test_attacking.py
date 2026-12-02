"""Box entries against hand-computed values on an invented match.

A box entry is a completed pass, or a carry, that starts outside the opponent's penalty
area and ends inside it (x >= 102, 18 <= y <= 62, in the attacking frame).

Northland, 4 possessions:
- p1: pass 90,40 -> 110,40 complete                ENTRY
      pass 95,40 -> 108,30 incomplete              no (not completed)
- p2: carry 100,40 -> 105,40                       ENTRY
      pass 104,40 -> 110,40 complete               no (starts in the box)
- p3: pass 90,10 -> 110,10 complete                no (ends wide of the box)
      pass 80,40 -> 103,60 complete (minute 50)    ENTRY
- p7: pass 40,40 -> 60,40 complete                 no
Southland, 2 possessions:
- p4: pass 70,40 -> 105,40 complete                ENTRY
- p5: carry 60,40 -> 70,40                         no
Shootout (period 5): a Northland entry that must not count.

Northland: 3 entries / 4 possessions = 0.75. Southland: 1 / 2 = 0.5.
"""

import pytest

from faa.metrics import attacking
from faa.metrics.aggregate import tournament_table
from faa.metrics.core import EventFilter
from tests.fixtures import AWAY, event
from tests.metrics.helpers import frame

N, S = "Northland", "Southland"
INCOMPLETE = {"outcome": {"name": "Incomplete"}}


def _pass(i: int, start: list[float], end: list[float], poss: int, **kw: object) -> dict:
    extra = kw.pop("extra", {})
    return event(i, "Pass", location=start, possession=poss,
                 **{"pass": {"end_location": end, **extra}}, **kw)  # type: ignore[arg-type]  # fmt: skip


def _carry(i: int, start: list[float], end: list[float], poss: int, **kw: object) -> dict:
    return event(i, "Carry", location=start, possession=poss,
                 **{"carry": {"end_location": end}}, **kw)  # type: ignore[arg-type]  # fmt: skip


def _match() -> list[dict]:
    return [
        _pass(1, [90.0, 40.0], [110.0, 40.0], 1, minute=5),
        _pass(2, [95.0, 40.0], [108.0, 30.0], 1, minute=6, extra=INCOMPLETE),
        _carry(3, [100.0, 40.0], [105.0, 40.0], 2, minute=20),
        _pass(4, [104.0, 40.0], [110.0, 40.0], 2, minute=20),
        _pass(5, [90.0, 10.0], [110.0, 10.0], 3, minute=30),
        _pass(6, [80.0, 40.0], [103.0, 60.0], 3, minute=50, period=2),
        _pass(7, [40.0, 40.0], [60.0, 40.0], 7, minute=70, period=2),
        _pass(8, [70.0, 40.0], [105.0, 40.0], 4, minute=35, team=AWAY),
        _carry(9, [60.0, 40.0], [70.0, 40.0], 5, minute=40, team=AWAY),
        _pass(10, [90.0, 40.0], [110.0, 40.0], 9, minute=120, period=5),  # shootout
    ]


@pytest.fixture
def df():  # type: ignore[no-untyped-def]
    return frame(_match())


def test_box_entries_counts_passes_and_carries(df) -> None:  # type: ignore[no-untyped-def]
    r = attacking.box_entries(df, EventFilter())
    assert r.values == {N: 3, S: 1}
    assert sorted(r.event_ids) == ["ev-0001", "ev-0003", "ev-0006", "ev-0008"]
    assert r.details["by_type"] == {N: {"passes": 2, "carries": 1}, S: {"passes": 1, "carries": 0}}
    assert r.details["possessions"] == {N: 4, S: 2}
    assert r.details["per_possession"] == {N: 0.75, S: 0.5}


def test_box_entries_per_possession(df) -> None:  # type: ignore[no-untyped-def]
    r = attacking.box_entries_per_possession(df, EventFilter())
    assert r.values == {N: 0.75, S: 0.5}
    assert r.details["entries"] == {N: 3, S: 1}


def test_filters_team_and_window(df) -> None:  # type: ignore[no-untyped-def]
    first_half = attacking.box_entries(df, EventFilter(team=N, period=1))
    assert first_half.values == {N: 2}
    assert first_half.details["possessions"] == {N: 3}  # p1, p2, p3 have first-half events
    assert first_half.details["per_possession"] == {N: 0.67}
    none = attacking.box_entries(df, EventFilter(team=S, minute_from=60))
    assert none.values == {S: 0} and none.details["per_possession"] == {S: None}


def test_tournament_per_possession_is_pooled() -> None:
    """Across matches the rate is total entries / total possessions, not a mean of rates."""
    m1 = attacking.box_entries(frame(_match(), match_id=1), EventFilter())
    # Match 2: Northland 1 entry in 1 possession (rate 1.0).
    m2 = attacking.box_entries(frame([_pass(1, [90.0, 40.0], [110.0, 40.0], 1)], match_id=2),
                               EventFilter())  # fmt: skip
    rows = {r["key"]: r for r in tournament_table("box_entries_per_possession", [m1, m2])}
    assert rows[N]["value"] == 0.8  # (3 + 1) / (4 + 1); a mean of rates would say 0.875
    assert rows[N]["rank"] == 1
    totals = {r["key"]: r["value"] for r in tournament_table("box_entries", [m1, m2])}
    assert totals == {N: 4, S: 1}


def test_offsides_count_offside_passes_and_offside_events() -> None:
    """Northland: 2 offside passes and 1 offside event = 3 (a normal and an incomplete
    pass don't count). Southland: 1 offside event. A shootout row never counts."""
    offside = {"outcome": {"name": "Pass Offside"}}
    df = frame([
        _pass(1, [70.0, 40.0], [100.0, 40.0], 1, minute=10, extra=offside),
        _pass(2, [60.0, 30.0], [95.0, 30.0], 1, minute=20, extra=offside),
        event(3, "Offside", location=[101.0, 35.0], possession=2, minute=55, period=2),
        _pass(4, [50.0, 40.0], [60.0, 40.0], 2, minute=56, period=2),
        _pass(5, [60.0, 40.0], [90.0, 40.0], 2, minute=57, period=2, extra=INCOMPLETE),
        event(6, "Offside", location=[100.0, 40.0], possession=3, minute=30, team=AWAY),
        event(7, "Offside", location=[100.0, 40.0], possession=9, minute=120, period=5),
    ])  # fmt: skip
    r = attacking.offsides(df, EventFilter())
    assert r.values == {N: 3, S: 1}
    assert sorted(r.event_ids) == ["ev-0001", "ev-0002", "ev-0003", "ev-0006"]
    assert r.details["by_type"] == {N: {"offside_passes": 2, "offside_events": 1},
                                    S: {"offside_passes": 0, "offside_events": 1}}  # fmt: skip
    # The other side of the same number: how often each team caught its opponent offside.
    assert r.details["caught_opponent_offside"] == {N: 1, S: 3}
    assert attacking.offsides(df, EventFilter(team=N, period=1)).values == {N: 2}
    totals = {r["key"]: r["value"] for r in tournament_table("offsides", [r, r])}
    assert totals == {N: 6, S: 2}
