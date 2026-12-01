"""Set pieces: corner and free-kick routines and what they led to.

Outcome = shots by the same team later in the same possession (StatsBomb keeps a
possession going while the attack built from the set piece continues), with their
xG (our model's `xg` column) and goals.
"""

from __future__ import annotations

from typing import Any, Literal

import polars as pl

from faa.metrics.core import EventFilter, MetricResult, apply_filter, enrich

SHORT_CORNER_MAX_LENGTH = 20.0
BOX_X, BOX_Y_LOW, BOX_Y_HIGH = 102.0, 18.0, 62.0
EDGE_OF_BOX_X = 96.0
ATTACKING_FREE_KICK_MIN_X = 60.0  # free kicks in the opponent's half
_THIRD = (BOX_Y_HIGH - BOX_Y_LOW) / 3


def in_box(x: float | None, y: float | None) -> bool:
    return x is not None and y is not None and x >= BOX_X and BOX_Y_LOW <= y <= BOX_Y_HIGH


def corner_delivery(
    length: float | None, technique: str | None, end_x: float | None, end_y: float | None
) -> str:
    """short / inswinging / outswinging / straight / other."""
    if (length is not None and length < SHORT_CORNER_MAX_LENGTH) and not in_box(end_x, end_y):
        return "short"
    return {"Inswinging": "inswinging", "Outswinging": "outswinging", "Straight": "straight"}.get(
        technique or "", "other"
    )


def corner_target_zone(start_y: float, end_x: float | None, end_y: float | None) -> str:
    """near_post / central / far_post (box thirds relative to the corner's side),
    edge_of_box, or outside."""
    if end_x is None or end_y is None:
        return "outside"
    if in_box(end_x, end_y):
        third = int(min((end_y - BOX_Y_LOW) // _THIRD, 2))  # 0 = low-y third
        near = 0 if start_y < 40 else 2
        return "near_post" if third == near else ("far_post" if third == 2 - near else "central")
    if EDGE_OF_BOX_X <= end_x < BOX_X and BOX_Y_LOW <= end_y <= BOX_Y_HIGH:
        return "edge_of_box"
    return "outside"


def free_kick_routine(is_shot: bool, end_x: float | None, end_y: float | None) -> str:
    """direct_shot / into_box / other."""
    if is_shot:
        return "direct_shot"
    return "into_box" if in_box(end_x, end_y) else "other"


def _outcomes(events: pl.DataFrame, takes: pl.DataFrame) -> dict[str, dict[str, Any]]:
    """Per set-piece event id: shots, xG and goals that followed in its possession."""
    shots = events.filter((pl.col("type") == "Shot") & (pl.col("period") < 5)).select(
        "match_id",
        "possession",
        "team",
        "index",
        "outcome",
        pl.col("xg").fill_null(0.0),
        pl.col("id").alias("shot_id"),
    )
    joined = takes.select(
        "id", "match_id", "possession", "team", pl.col("index").alias("take_index")
    ).join(shots, on=["match_id", "possession", "team"], how="inner")
    joined = joined.filter(pl.col("index") > pl.col("take_index"))
    out: dict[str, dict[str, Any]] = {}
    for r in joined.iter_rows(named=True):
        o = out.setdefault(r["id"], {"shots": 0, "xg": 0.0, "goals": 0, "shot_ids": []})
        o["shots"] += 1
        o["xg"] += float(r["xg"])
        o["goals"] += int(r["outcome"] == "Goal")
        o["shot_ids"].append(r["shot_id"])
    return out


def set_pieces(
    events: pl.DataFrame, f: EventFilter, *, kind: Literal["corner", "free_kick"] = "corner"
) -> MetricResult:
    """Count of set pieces per routine type, with shots, xG and goals per routine in
    `details.by_routine`, and every delivery (for the delivery map) in `details.deliveries`."""
    ev = enrich(events)
    window = apply_filter(ev, f)
    if kind == "corner":
        takes = window.filter(pl.col("pass_type") == "Corner")
    else:
        takes = window.filter(
            ((pl.col("pass_type") == "Free Kick") | (pl.col("shot_type") == "Free Kick"))
            & (pl.col("location_x") >= ATTACKING_FREE_KICK_MIN_X)
        )
    outcomes = _outcomes(ev, takes)
    deliveries = []
    for r in takes.sort("match_id", "index").iter_rows(named=True):
        if kind == "corner":
            routine = corner_delivery(r["pass_length"], r["pass_technique"], r["end_x"], r["end_y"])
            zone = corner_target_zone(r["location_y"], r["end_x"], r["end_y"])
        else:
            routine = free_kick_routine(r["type"] == "Shot", r["end_x"], r["end_y"])
            zone = "box" if in_box(r["end_x"], r["end_y"]) else "outside"
        o = outcomes.get(r["id"], {"shots": 0, "xg": 0.0, "goals": 0, "shot_ids": []})
        if r["type"] == "Shot":  # a direct free kick is its own shot
            o = {
                "shots": 1,
                "xg": float(r["xg"] or 0),
                "goals": int(r["outcome"] == "Goal"),
                "shot_ids": [r["id"]],
            }
        deliveries.append(
            {
                "event_id": r["id"],
                "team": r["team"],
                "player": r["player"],
                "minute": r["minute"],
                "routine": routine,
                "target_zone": zone,
                "start": [r["location_x"], r["location_y"]],
                "end": [r["end_x"], r["end_y"]],
                **{k: (round(v, 4) if k == "xg" else v) for k, v in o.items()},
            }
        )
    by_routine: dict[str, dict[str, float | int]] = {}
    for d in deliveries:
        agg = by_routine.setdefault(
            d["routine"], {"count": 0, "shots": 0, "xg": 0.0, "goals": 0, "led_to_shot": 0}
        )
        agg["count"] += 1
        agg["shots"] += d["shots"]
        agg["xg"] = round(float(agg["xg"]) + d["xg"], 4)
        agg["goals"] += d["goals"]
        agg["led_to_shot"] += int(d["shots"] > 0)
    return MetricResult(
        "set_pieces",
        {k: v["count"] for k, v in sorted(by_routine.items())},
        f"{kind}s",
        {**f.as_dict(), "kind": kind},
        [d["event_id"] for d in deliveries]
        + [s for d in deliveries for s in d["shot_ids"] if s != d["event_id"]],
        {
            "by_routine": by_routine,
            "totals": {
                "count": len(deliveries),
                "shots": sum(d["shots"] for d in deliveries),
                "xg": round(sum(d["xg"] for d in deliveries), 4),
                "goals": sum(d["goals"] for d in deliveries),
                "led_to_shot": sum(int(d["shots"] > 0) for d in deliveries),
            },
            "deliveries": deliveries,
        },
    )
