"""Set pieces on invented corners and free kicks (hand-computed).

Corners by Northland, all from the low-y corner flag (y = 0.1):
- c1: inswinging, lands at (112, 25): box, low-y third = near post. Possession 1 ends
  with a headed goal (xg 0.3).
- c2: outswinging, lands at (110, 55): box, high-y third = far post. No shot.
- c3: short, 8 long, to (115, 8): outside the box.
Free kicks:
- f1: direct shot from (95, 40), saved, xg 0.06.
- f2: crossed into the box from (80, 10) to (110, 40); possession 5 leads to a shot (xg 0.1).
- f3: in their own half (x = 30): ignored.
"""

from typing import Any

import pytest

from faa.metrics.core import EventFilter
from faa.metrics.set_pieces import corner_delivery, corner_target_zone, set_pieces
from tests.fixtures import event, shot
from tests.metrics.helpers import frame


def _corner(
    i: int, poss: int, end: list[float], technique: str | None, length: float
) -> dict[str, Any]:
    body: dict[str, Any] = {"type": {"name": "Corner"}, "end_location": end, "length": length}
    if technique:
        body["technique"] = {"name": technique}
    return event(
        i,
        "Pass",
        possession=poss,
        location=[119.9, 0.1],
        play_pattern="From Corner",
        **{"pass": body},
    )


def _events() -> list[dict[str, Any]]:
    fk = {"type": {"name": "Free Kick"}}
    return [
        _corner(1, 1, [112.0, 25.0], "Inswinging", 30.0),
        {**shot(2, [112.0, 25.0], outcome="Goal", body_part="Head"), "possession": 1, "id": "s-1"},
        _corner(3, 2, [110.0, 55.0], "Outswinging", 56.0),
        _corner(4, 3, [115.0, 8.0], None, 8.0),
        {
            **shot(5, [95.0, 40.0], outcome="Saved", shot_type="Free Kick"),
            "possession": 4,
            "id": "f-1",
        },
        event(
            6,
            "Pass",
            possession=5,
            location=[80.0, 10.0],
            **{"pass": {**fk, "end_location": [110.0, 40.0]}},
        ),
        {**shot(7, [110.0, 40.0]), "possession": 5, "id": "s-2"},
        event(
            8,
            "Pass",
            possession=6,
            location=[30.0, 40.0],
            **{"pass": {**fk, "end_location": [50.0, 40.0]}},
        ),
    ]


XG = {"s-1": 0.3, "f-1": 0.06, "s-2": 0.1}


def test_classifiers() -> None:
    assert corner_delivery(8.0, None, 115.0, 8.0) == "short"
    assert corner_delivery(8.0, "Inswinging", 104.0, 38.0) == "inswinging"  # short but into the box
    assert corner_delivery(40.0, None, 110.0, 40.0) == "other"
    assert corner_target_zone(0.1, 112.0, 25.0) == "near_post"
    assert corner_target_zone(79.9, 112.0, 25.0) == "far_post"  # same spot, other corner
    assert corner_target_zone(0.1, 110.0, 40.0) == "central"
    assert corner_target_zone(0.1, 99.0, 40.0) == "edge_of_box"


def test_corners() -> None:
    r = set_pieces(frame(_events(), XG), EventFilter(), kind="corner")
    assert r.values == {"inswinging": 1, "outswinging": 1, "short": 1}
    assert r.details["by_routine"]["inswinging"] == {
        "count": 1,
        "shots": 1,
        "xg": 0.3,
        "goals": 1,
        "led_to_shot": 1,
    }
    zones = [d["target_zone"] for d in r.details["deliveries"]]
    assert zones == ["near_post", "far_post", "outside"]
    # Totals over the three corners: one led to a goal from a 0.3 xG shot.
    assert r.details["totals"] == {"count": 3, "shots": 1, "xg": 0.3, "goals": 1, "led_to_shot": 1}
    assert "s-1" in r.event_ids


def test_free_kicks() -> None:
    r = set_pieces(frame(_events(), XG), EventFilter(), kind="free_kick")
    assert r.values == {"direct_shot": 1, "into_box": 1}  # own-half free kick ignored
    assert r.details["by_routine"]["direct_shot"]["xg"] == pytest.approx(0.06)
    assert r.details["by_routine"]["into_box"] == {
        "count": 1,
        "shots": 1,
        "xg": 0.1,
        "goals": 0,
        "led_to_shot": 1,
    }
    assert r.details["totals"]["count"] == 2 and r.details["totals"]["xg"] == pytest.approx(0.16)
