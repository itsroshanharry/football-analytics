"""xT value iteration on a hand-solvable 2 x 1 grid (cells L = x<60, R = x>=60).

Right cell R: 4 shots (2 goals) and 4 successful moves that stay in R.
  s = 4/8 = 0.5, g = 0.5, m = 0.5, T(R->R) = 1
  xT_R = 0.5*0.5 + 0.5*1*xT_R  =>  xT_R = 0.25 / 0.5 = 0.5
Left cell L: 4 moves, 2 successful into R, 2 failed. No shots.
  s = 0, m = 1, T(L->R) = 2/4 = 0.5
  xT_L = 1 * 0.5 * xT_R = 0.25
"""

import numpy as np
import pytest

from faa.models.xt.fit import XTGrid, cell_index, fit_xt


def _fit() -> XTGrid:
    start_x = [90, 90, 90, 90, 30, 30, 30, 30]
    end_x = [100, 100, 100, 100, 70, 70, 70, 70]
    success = [True, True, True, True, True, True, False, False]
    y = [40] * 8
    return fit_xt(
        (start_x, y),
        (end_x, y),
        success,
        ([100, 100, 100, 100], [40] * 4),
        [True, True, False, False],
        nx=2,
        ny=1,
    )


def test_cell_index_and_edges() -> None:
    assert cell_index([0, 59.9, 60, 120], [0, 0, 79.9, 80], nx=2, ny=2).tolist() == [0, 0, 3, 3]


def test_value_iteration_hand_solved() -> None:
    grid = _fit()
    assert grid.values[0, 1] == pytest.approx(0.5, abs=1e-6)
    assert grid.values[0, 0] == pytest.approx(0.25, abs=1e-6)
    assert grid.shot_prob[0].tolist() == [0.0, 0.5]
    assert grid.goal_prob[0, 1] == 0.5
    assert (grid.n_moves, grid.n_shots) == (8, 4)


def test_value_at_and_roundtrip() -> None:
    grid = _fit()
    assert grid.value_at([10, 110], [40, 40]) == pytest.approx([0.25, 0.5], abs=1e-6)
    again = XTGrid.from_dict(grid.to_dict())
    assert np.allclose(again.values, grid.values, atol=1e-6)


def test_match_actions_and_wc2022_guard() -> None:
    from pathlib import Path

    from faa.models.xt.data import build_xt_data, match_actions
    from tests.fixtures import event, shot

    events = [
        event(1, "Pass", location=[50.0, 40.0], **{"pass": {"end_location": [70.0, 40.0]}}),
        event(
            2,
            "Pass",
            location=[70.0, 40.0],
            **{"pass": {"end_location": [90.0, 40.0], "outcome": {"name": "Incomplete"}}},
        ),
        event(3, "Carry", location=[70.0, 40.0], carry={"end_location": [80.0, 35.0]}),
        event(
            7,
            "Pass",
            location=[119.0, 1.0],
            **{"pass": {"end_location": [110.0, 40.0], "type": {"name": "Corner"}}},
        ),
        shot(8, [100.0, 40.0], shot_type="Free Kick"),
        shot(4, [110.0, 40.0], outcome="Goal"),
        shot(5, [108.0, 40.0], shot_type="Penalty"),
        shot(6, [108.0, 40.0], period=5),
    ]
    moves, shots = match_actions(1, events)
    assert [(m["type"], m["success"]) for m in moves] == [
        ("Pass", True),
        ("Pass", False),
        ("Carry", True),
    ]
    assert shots == [{"match_id": 1, "x": 110.0, "y": 40.0, "goal": True}]
    with pytest.raises(ValueError, match="held out"):
        build_xt_data(None, Path(), competitions=[(43, 106)])  # type: ignore[arg-type]
