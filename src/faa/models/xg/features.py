"""xG features from a shot, its key pass, the events before it and its freeze frame.

Pure functions, no I/O. Coordinates are in the shooting team's frame (attacking
x=120; docs/DATA_DICTIONARY.md). Nothing observed after the shot is used (no end
location, outcome, deflection or StatsBomb xG), so there is no target leakage.
"""

from __future__ import annotations

import math
from typing import Any

GOAL_X, GOAL_Y = 120.0, 40.0
POST_LOW, POST_HIGH = 36.0, 44.0  # y of the posts; goal mouth is 8 units wide
NEAR_RADIUS = 5.0  # "close" defender radius, pitch units (~yards)
REBOUND_SECONDS = 3.0

NAN = float("nan")
Point = tuple[float, float]


# --- Geometry --------------------------------------------------------------------------


def distance_to_goal(x: float, y: float) -> float:
    return math.hypot(GOAL_X - x, GOAL_Y - y)


def goal_angle(x: float, y: float) -> float:
    """Angle (radians) subtended by the goal mouth at the shot location."""
    a = math.atan2(POST_LOW - y, GOAL_X - x)
    b = math.atan2(POST_HIGH - y, GOAL_X - x)
    return abs(b - a)


def in_triangle(p: Point, a: Point, b: Point, c: Point) -> bool:
    """True if p is inside (or on an edge of) triangle abc."""

    def cross(o: Point, u: Point, v: Point) -> float:
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])

    d1, d2, d3 = cross(a, b, p), cross(b, c, p), cross(c, a, p)
    has_neg = d1 < 0 or d2 < 0 or d3 < 0
    has_pos = d1 > 0 or d2 > 0 or d3 > 0
    return not (has_neg and has_pos)


def distance_to_line(p: Point, a: Point, b: Point) -> float:
    """Perpendicular distance from p to the line through a and b."""
    (x0, y0), (x1, y1), (x2, y2) = p, a, b
    return abs((y2 - y1) * x0 - (x2 - x1) * y0 + x2 * y1 - y2 * x1) / math.hypot(x2 - x1, y2 - y1)


# --- Feature groups ------------------------------------------------------------------


def _name(obj: Any) -> str | None:
    return obj.get("name") if isinstance(obj, dict) else None


def _snake(name: str | None) -> str:
    return (name or "none").lower().replace(" ", "_").replace("-", "_")


def body_part_group(name: str | None) -> str:
    if name in ("Right Foot", "Left Foot"):
        return "foot"
    return "head" if name == "Head" else "other"


def assist_type(key_pass: dict[str, Any] | None) -> str:
    """How the shot was set up: through_ball, cut_back, cross, switch, set_piece,
    a pass height (ground/low/high), or none."""
    if not key_pass:
        return "none"
    p = key_pass.get("pass", {})
    if p.get("through_ball") or _name(p.get("technique")) == "Through Ball":
        return "through_ball"
    if p.get("cut_back"):
        return "cut_back"
    if p.get("cross"):
        return "cross"
    if p.get("switch"):
        return "switch"
    if _name(p.get("type")) in ("Corner", "Free Kick", "Throw-in"):
        return "set_piece"
    return _snake(_name(p.get("height")))  # ground_pass / low_pass / high_pass


def freeze_frame_features(shot_xy: Point, frame: list[dict[str, Any]] | None) -> dict[str, float]:
    """Defenders and keeper around the shot, from the event's shot freeze frame."""
    keys = (
        "ff_n_def_cone",
        "ff_n_att_cone",
        "ff_gk_in_cone",
        "ff_gk_dist_goal",
        "ff_gk_offset",
        "ff_nearest_def",
        "ff_n_def_near",
        "ff_n_players",
    )
    if not frame:
        return dict.fromkeys(keys, NAN)
    cone = (shot_xy, (GOAL_X, POST_LOW), (GOAL_X, POST_HIGH))
    opponents = [p for p in frame if not p.get("teammate")]
    keepers = [p for p in opponents if _name(p.get("position")) == "Goalkeeper"]
    defenders = [p for p in opponents if p not in keepers]

    def xy(p: dict[str, Any]) -> Point:
        return float(p["location"][0]), float(p["location"][1])

    def dist(p: dict[str, Any]) -> float:
        return math.dist(shot_xy, xy(p))

    gk = xy(keepers[0]) if keepers else None
    return {
        "ff_n_def_cone": float(sum(in_triangle(xy(p), *cone) for p in defenders)),
        "ff_n_att_cone": float(sum(in_triangle(xy(p), *cone) for p in frame if p.get("teammate"))),
        "ff_gk_in_cone": float(in_triangle(gk, *cone)) if gk else NAN,
        "ff_gk_dist_goal": math.dist(gk, (GOAL_X, GOAL_Y)) if gk else NAN,
        "ff_gk_offset": distance_to_line(gk, shot_xy, (GOAL_X, GOAL_Y))
        if gk and shot_xy != (GOAL_X, GOAL_Y)
        else NAN,
        "ff_nearest_def": min((dist(p) for p in defenders), default=NAN),
        "ff_n_def_near": float(sum(dist(p) <= NEAR_RADIUS for p in defenders)),
        "ff_n_players": float(len(frame)),
    }


def is_rebound(shot_event: dict[str, Any], previous: list[dict[str, Any]]) -> bool:
    """A shot or keeper save in the same possession within a few seconds before."""
    t = shot_event.get("period_seconds")
    if t is None:
        return False
    return any(
        p.get("type") in ("Shot", "Goal Keeper")
        and 0 <= t - p.get("period_seconds", -1e9) <= REBOUND_SECONDS
        for p in previous
    )


def shot_features(
    shot_event: dict[str, Any],
    key_pass: dict[str, Any] | None = None,
    previous: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """All features for one shot (a raw StatsBomb shot event)."""
    s = shot_event["shot"]
    x, y = float(shot_event["location"][0]), float(shot_event["location"][1])
    kp = (key_pass or {}).get("pass", {})
    return {
        "x": x,
        "y": y,
        "distance": distance_to_goal(x, y),
        "angle": goal_angle(x, y),
        "body_part": body_part_group(_name(s.get("body_part"))),
        "shot_type": _snake(_name(s.get("type"))),
        "technique": _snake(_name(s.get("technique"))),
        "play_pattern": _snake(_name(shot_event.get("play_pattern"))),
        "assist_type": assist_type(key_pass),
        "assist_length": float(kp["length"]) if "length" in kp else NAN,
        "first_time": bool(s.get("first_time", False)),
        "under_pressure": bool(shot_event.get("under_pressure", False)),
        "one_on_one": bool(s.get("one_on_one", False)),
        "open_goal": bool(s.get("open_goal", False)),
        "follows_dribble": bool(s.get("follows_dribble", False)),
        "aerial_won": bool(s.get("aerial_won", False)),
        "redirect": bool(s.get("redirect", False)),
        "rebound": is_rebound(shot_event, previous or []),
        "has_freeze_frame": bool(s.get("freeze_frame")),
        **freeze_frame_features((x, y), s.get("freeze_frame")),
    }


BASE_NUMERIC = ["x", "y", "distance", "angle", "assist_length"]
BOOLEAN = [
    "first_time",
    "under_pressure",
    "one_on_one",
    "open_goal",
    "follows_dribble",
    "aerial_won",
    "redirect",
    "rebound",
]
CATEGORICAL = ["body_part", "shot_type", "technique", "play_pattern", "assist_type"]
FREEZE_FRAME = [
    "ff_n_def_cone",
    "ff_n_att_cone",
    "ff_gk_in_cone",
    "ff_gk_dist_goal",
    "ff_gk_offset",
    "ff_nearest_def",
    "ff_n_def_near",
    "ff_n_players",
]
FEATURE_SETS = {
    "base": BASE_NUMERIC + BOOLEAN + CATEGORICAL,
    "freeze_frame": BASE_NUMERIC + BOOLEAN + CATEGORICAL + FREEZE_FRAME,
}
