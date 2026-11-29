"""Build `events`-shaped frames from hand-made fixtures, through the real flattening."""

from __future__ import annotations

from typing import Any

import polars as pl

from faa.ingest.flatten import event_row
from faa.ingest.store import SCHEMAS


def frame(
    events: list[dict[str, Any]], xg: dict[str, float] | None = None, match_id: int = 1
) -> pl.DataFrame:
    """Events frame as the DuckDB reader returns it, with our model's `xg` per shot id."""
    rows = [event_row(match_id, e) for e in events]
    df = pl.from_dicts(rows, schema=SCHEMAS["events"])
    xg = xg or {}
    return df.with_columns(
        pl.col("id").replace_strict(xg, default=None, return_dtype=pl.Float64).alias("xg")
    )
