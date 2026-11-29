"""Value passes and carries by Expected Threat added (xT(end) - xT(start)).

Only successful open-play moves are valued (a completed pass, or any carry), as in the
original xT; failed moves count as 0, and set-piece passes (corners, free kicks,
throw-ins, goal kicks, kick-offs) are not valued. The grid is fitted on other tournaments
(faa.models.xt) and passed in, so these functions stay pure.

A move is *progressive* when it ends at least 25% closer to the centre of the goal
than it started.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import polars as pl

from faa.metrics.core import EventFilter, MetricResult, apply_filter, enrich
from faa.models.xt.data import SET_PIECE_PASS_TYPES
from faa.models.xt.fit import XTGrid

GOAL_X, GOAL_Y = 120.0, 40.0
PROGRESSIVE_SHARE = 0.75


def value_moves(events: pl.DataFrame, grid: XTGrid) -> pl.DataFrame:
    """Successful open-play passes and carries with xt_start, xt_end, xt_added and
    progressive."""
    moves = enrich(events).filter(
        pl.col("type").is_in(["Pass", "Carry"])
        & pl.col("end_x").is_not_null()
        & pl.col("location_x").is_not_null()
        & ((pl.col("type") == "Carry") | pl.col("outcome").is_null())
        & ~pl.col("pass_type").fill_null("").is_in(SET_PIECE_PASS_TYPES)
    )
    if moves.height == 0:
        return moves.with_columns(
            pl.lit(None, pl.Float64).alias(c) for c in ("xt_start", "xt_end", "xt_added")
        ).with_columns(pl.lit(None, pl.Boolean).alias("progressive"))
    start = grid.value_at(moves["location_x"].to_numpy(), moves["location_y"].to_numpy())
    end = grid.value_at(moves["end_x"].to_numpy(), moves["end_y"].to_numpy())
    d_start = np.hypot(
        GOAL_X - moves["location_x"].to_numpy(), GOAL_Y - moves["location_y"].to_numpy()
    )
    d_end = np.hypot(GOAL_X - moves["end_x"].to_numpy(), GOAL_Y - moves["end_y"].to_numpy())
    return moves.with_columns(
        pl.Series("xt_start", start),
        pl.Series("xt_end", end),
        pl.Series("xt_added", end - start),
        pl.Series("progressive", d_end <= PROGRESSIVE_SHARE * d_start),
    )


def xt_added(
    events: pl.DataFrame,
    f: EventFilter,
    grid: XTGrid,
    *,
    by: Literal["team", "player"] = "team",
    move_type: Literal["pass", "carry"] | None = None,
    progressive_only: bool = False,
    top_n: int = 5,
) -> MetricResult:
    """Total xT added by successful moves, per team or per player (sorted, highest first).
    `details.top_moves` lists the most valuable moves with their event IDs."""
    moves = value_moves(apply_filter(events, f), grid)
    if move_type:
        moves = moves.filter(pl.col("type") == move_type.capitalize())
    if progressive_only:
        moves = moves.filter(pl.col("progressive"))
    totals = (
        moves.group_by(by).agg(pl.col("xt_added").sum().alias("xt")).sort("xt", descending=True)
        if moves.height
        else pl.DataFrame({by: [], "xt": []})
    )
    top = moves.sort("xt_added", descending=True).head(top_n)
    return MetricResult(
        "xt_added",
        {str(k): round(float(v), 4) for k, v in totals.iter_rows()},
        "expected threat",
        {**f.as_dict(), "by": by, "move_type": move_type, "progressive_only": progressive_only},
        [str(x) for x in moves["id"].to_list()],
        {
            "moves": moves.height,
            "top_moves": [
                {
                    "event_id": r["id"],
                    "player": r["player"],
                    "team": r["team"],
                    "type": r["type"],
                    "minute": r["minute"],
                    "start": [r["location_x"], r["location_y"]],
                    "end": [r["end_x"], r["end_y"]],
                    "xt_added": round(float(r["xt_added"]), 4),
                }
                for r in top.iter_rows(named=True)
            ],
        },
    )
