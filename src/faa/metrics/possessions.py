"""Possession sequences, built from events (pure).

A possession is StatsBomb's `possession` number within a match: an unbroken spell in
which one team (`possession_team`) has the ball. Shootouts are excluded.
"""

from __future__ import annotations

import polars as pl


def build_possessions(events: pl.DataFrame) -> pl.DataFrame:
    """One row per (match_id, possession), in match order.

    start_x/start_y/start_type come from the first event *by the team in possession*,
    in that team's frame. `xg` needs our model's per-shot `xg` column (null otherwise).
    """
    ev = events.filter(pl.col("period") < 5).sort("match_id", "index")
    own = ev.filter(pl.col("team") == pl.col("possession_team"))
    has_xg = "xg" in ev.columns
    base = ev.group_by("match_id", "possession", maintain_order=True).agg(
        pl.col("possession_team").first().alias("team"),
        pl.col("possession_team_id").first().alias("team_id"),
        pl.col("period").first(),
        pl.col("minute").first().alias("start_minute"),
        pl.col("period_seconds").first().alias("start_seconds"),
        (pl.col("period_seconds") + pl.col("duration").fill_null(0)).max().alias("end_seconds"),
        pl.col("play_pattern").first(),
        pl.len().alias("n_events"),
        pl.col("id").first().alias("first_event_id"),
    )
    starts = own.group_by("match_id", "possession", maintain_order=True).agg(
        pl.col("location_x").first().alias("start_x"),
        pl.col("location_y").first().alias("start_y"),
        pl.col("type").first().alias("start_type"),
        pl.col("id").first().alias("start_event_id"),
        (pl.col("type") == "Shot").sum().alias("shots"),
        ((pl.col("type") == "Shot") & (pl.col("outcome") == "Goal")).sum().alias("goals"),
        (pl.col("xg").sum() if has_xg else pl.lit(None, pl.Float64)).alias("xg"),
    )
    return base.join(starts, on=["match_id", "possession"], how="left").with_columns(
        pl.col("shots").fill_null(0), pl.col("goals").fill_null(0)
    )
