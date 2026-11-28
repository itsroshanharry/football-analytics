import json
import math

import pytest

from faa.models.xg.contexts import shot_contexts
from faa.models.xg.features import (
    FEATURE_SETS,
    assist_type,
    distance_to_goal,
    freeze_frame_features,
    goal_angle,
    in_triangle,
    shot_features,
)
from tests.fixtures import event, ff_player, match, shot

COMP = {
    "competition_id": 9,
    "season_id": 1,
    "competition_name": "Test League",
    "season_name": "2015/2016",
    "competition_gender": "male",
}


def test_geometry_hand_computed() -> None:
    assert distance_to_goal(108, 40) == 12
    assert distance_to_goal(117, 36) == 5  # 3-4-5 triangle
    # Central, 12 out: 2 * atan(4 / 12)
    assert goal_angle(108, 40) == pytest.approx(2 * math.atan(4 / 12))
    # On the goal line beside the post, the goal mouth subtends no angle.
    assert goal_angle(120, 30) == pytest.approx(0.0)
    assert goal_angle(119, 40) > goal_angle(108, 40) > goal_angle(90, 40)


def test_in_triangle() -> None:
    cone = ((108.0, 40.0), (120.0, 36.0), (120.0, 44.0))
    assert in_triangle((115.0, 40.0), *cone)
    assert in_triangle((120.0, 40.0), *cone)  # on an edge counts
    assert not in_triangle((115.0, 30.0), *cone)
    assert not in_triangle((100.0, 40.0), *cone)


def test_freeze_frame_features_hand_computed() -> None:
    frame = [
        ff_player(118.0, 40.0, keeper=True),  # keeper central on the line
        ff_player(114.0, 40.0),  # defender in the cone, 6 from the shooter
        ff_player(110.0, 35.0),  # outside the cone, sqrt(4+25) from the shooter
        ff_player(112.0, 41.0, teammate=True),  # attacker in the cone
    ]
    f = freeze_frame_features((108.0, 40.0), frame)
    assert f["ff_n_def_cone"] == 1
    assert f["ff_n_att_cone"] == 1
    assert f["ff_gk_in_cone"] == 1
    assert f["ff_gk_dist_goal"] == pytest.approx(2.0)
    assert f["ff_gk_offset"] == pytest.approx(0.0)
    assert f["ff_nearest_def"] == pytest.approx(math.sqrt(29))
    assert f["ff_n_def_near"] == 0  # none within 5 units
    assert f["ff_n_players"] == 4
    assert all(math.isnan(v) for v in freeze_frame_features((108.0, 40.0), None).values())


def test_assist_type() -> None:
    assert assist_type(None) == "none"
    assert assist_type({"pass": {"through_ball": True}}) == "through_ball"
    assert assist_type({"pass": {"technique": {"name": "Through Ball"}}}) == "through_ball"
    assert assist_type({"pass": {"cross": True, "height": {"name": "High Pass"}}}) == "cross"
    assert assist_type({"pass": {"type": {"name": "Corner"}}}) == "set_piece"
    assert assist_type({"pass": {"height": {"name": "Ground Pass"}}}) == "ground_pass"


def test_shot_features_full_row() -> None:
    s = shot(
        5,
        [108.0, 40.0],
        body_part="Head",
        first_time=True,
        freeze_frame=[ff_player(118, 40, keeper=True)],
    )
    kp = {"pass": {"cross": True, "length": 25.5}}
    f = shot_features(s, kp, previous=[])
    assert set(FEATURE_SETS["freeze_frame"]) <= set(f)
    assert (f["body_part"], f["shot_type"], f["assist_type"], f["assist_length"]) == (
        "head",
        "open_play",
        "cross",
        25.5,
    )
    assert f["first_time"] and f["has_freeze_frame"] and not f["rebound"]
    pen = shot_features(shot(6, [108.0, 40.0], shot_type="Penalty"))
    assert pen["shot_type"] == "penalty" and math.isnan(pen["ff_n_def_cone"])


def test_rebound_detection() -> None:
    s = {**shot(5, [110.0, 40.0]), "period_seconds": 100.0}
    assert shot_features(s, None, [{"type": "Goal Keeper", "period_seconds": 98.5}])["rebound"]
    assert not shot_features(s, None, [{"type": "Shot", "period_seconds": 90.0}])["rebound"]


def test_shot_contexts_excludes_shootouts_and_links_key_pass() -> None:
    kp = event(1, "Pass", location=[100.0, 20.0], eid="kp-1", **{"pass": {"cross": True}})
    events = [
        event(0, "Pass", location=[60.0, 40.0]),
        kp,
        shot(2, [110.0, 40.0], outcome="Goal", key_pass_id="kp-1"),
        shot(3, [108.0, 40.0], period=5),  # shootout: excluded
    ]
    frames = [{"event_uuid": "ev-0002", "visible_area": [], "freeze_frame": []}]
    rows = shot_contexts(match(), COMP, events, frames)
    assert len(rows) == 1
    r = rows[0]
    assert (r["is_goal"], r["has_360"], r["gender"]) == (True, True, "male")
    assert json.loads(r["key_pass_json"])["id"] == "kp-1"
    assert [p["type"] for p in json.loads(r["previous_json"])] == ["Pass", "Pass"]
