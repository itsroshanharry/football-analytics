"""xT valuation with the hand-solved 2 x 1 grid (xT_L = 0.25 for x < 60, xT_R = 0.5).

- Player 1 passes L -> R (complete):  +0.25, progressive (distance 70 -> 30)
- Player 1 passes R -> L (complete):  -0.25
- Player 2 carries L -> R:            +0.25 (distance 60 -> 50: not progressive)
- Player 2 passes L -> R, incomplete: not valued
- Player 2 takes a corner into R: a set piece, not valued
"""

from typing import Any

import pytest

from faa.metrics.core import EventFilter
from faa.metrics.xt import value_moves, xt_added
from tests.fixtures import event
from tests.metrics.helpers import frame
from tests.models.test_xt_fit import _fit


def _events() -> list[dict[str, Any]]:
    p = "pass"
    return [
        event(1, "Pass", player_id=1, location=[50.0, 40.0], **{p: {"end_location": [90.0, 40.0]}}),
        event(2, "Pass", player_id=1, location=[90.0, 40.0], **{p: {"end_location": [50.0, 40.0]}}),
        event(
            3,
            "Carry",
            player_id=2,
            location=[60.0 - 0.1, 40.0],
            carry={"end_location": [70.0, 40.0]},
        ),
        event(
            5,
            "Pass",
            player_id=2,
            location=[119.0, 1.0],
            **{p: {"end_location": [110.0, 40.0], "type": {"name": "Corner"}}},
        ),
        event(
            4,
            "Pass",
            player_id=2,
            location=[30.0, 40.0],
            **{p: {"end_location": [100.0, 40.0], "outcome": {"name": "Incomplete"}}},
        ),
    ]


def test_value_moves() -> None:
    v = value_moves(frame(_events()), _fit())
    # incomplete pass and corner excluded
    assert v["id"].to_list() == ["ev-0001", "ev-0002", "ev-0003"]
    assert v["xt_added"].to_list() == pytest.approx([0.25, -0.25, 0.25], abs=1e-6)
    assert v["progressive"].to_list() == [True, False, False]


def test_xt_added_by_player_and_filters() -> None:
    df, grid = frame(_events()), _fit()
    assert xt_added(df, EventFilter(), grid, by="player").values == pytest.approx(
        {"Player 2": 0.25, "Player 1": 0.0}, abs=1e-6
    )
    assert xt_added(df, EventFilter(), grid).values == pytest.approx({"Northland": 0.25}, abs=1e-6)
    prog = xt_added(df, EventFilter(), grid, by="player", progressive_only=True)
    assert prog.values == pytest.approx({"Player 1": 0.25}, abs=1e-6)
    passes_only = xt_added(df, EventFilter(), grid, by="player", move_type="pass")
    assert set(passes_only.values) == {"Player 1"}
    assert passes_only.details["top_moves"][0]["event_id"] == "ev-0001"


def test_no_moves() -> None:
    r = xt_added(frame(_events()), EventFilter(minute_from=50), _fit())
    assert r.values == {} and r.details["moves"] == 0


def test_passes_enriched() -> None:
    from faa.metrics.derived import passes_enriched

    out = passes_enriched(frame(_events()), _fit()).sort("id")
    assert out["id"].to_list() == ["ev-0001", "ev-0002", "ev-0004", "ev-0005"]  # passes only
    assert out["completed"].to_list() == [True, True, False, True]
    assert out["xt_added"].to_list()[:2] == pytest.approx([0.25, -0.25], abs=1e-6)
    assert out["xt_added"].to_list()[2:] == [None, None]  # failed pass, corner
    assert out["into_final_third"].to_list() == [True, False, False, False]
    assert out["into_box"].to_list() == [False, False, False, True]  # the corner lands in the box
