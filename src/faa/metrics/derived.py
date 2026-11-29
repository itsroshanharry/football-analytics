"""Derived tables for the analyst database (pure builders; written by `faa metrics build`).

- `possessions`: one row per possession (faa.metrics.possessions).
- `passes_enriched`: every pass with its recipient, type, success, progressive flag,
  final-third and box entries, and xT added (open-play completed passes only; null
  otherwise).
"""

from __future__ import annotations

import polars as pl

from faa.metrics.core import enrich
from faa.metrics.set_pieces import BOX_X, BOX_Y_HIGH, BOX_Y_LOW
from faa.metrics.xt import value_moves
from faa.models.xt.fit import XTGrid


def passes_enriched(events: pl.DataFrame, grid: XTGrid) -> pl.DataFrame:
    ev = enrich(events).filter((pl.col("type") == "Pass") & (pl.col("period") < 5))
    valued = value_moves(ev, grid).select("id", "xt_added", "progressive")
    end_in_box = (pl.col("end_x") >= BOX_X) & pl.col("end_y").is_between(BOX_Y_LOW, BOX_Y_HIGH)
    start_in_box = (pl.col("location_x") >= BOX_X) & pl.col("location_y").is_between(
        BOX_Y_LOW, BOX_Y_HIGH
    )
    return (
        ev.select(
            "id",
            "match_id",
            "period",
            "minute",
            "second",
            "possession",
            "team",
            "player",
            "pass_recipient",
            "pass_type",
            "pass_height",
            "pass_length",
            "pass_cross",
            "location_x",
            "location_y",
            "end_x",
            "end_y",
            "outcome",
            "under_pressure",
        )
        .with_columns(pl.col("outcome").is_null().alias("completed"))
        .with_columns(
            # Entries count completed passes only.
            (pl.col("completed") & (pl.col("location_x") < 80) & (pl.col("end_x") >= 80)).alias(
                "into_final_third"
            ),
            (pl.col("completed") & end_in_box & ~start_in_box).alias("into_box"),
        )
        .join(valued, on="id", how="left")
        .with_columns(pl.col("progressive").fill_null(False))
    )
