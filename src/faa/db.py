"""Read-only access to the analyst database, returning Polars frames for the metrics.

This is the only place metrics get their data from. The metric functions themselves
stay pure (CLAUDE.md rule 4).
"""

from __future__ import annotations

from pathlib import Path
from types import TracebackType
from typing import Any

import duckdb
import polars as pl

EVENTS_WITH_XG = """
    SELECT e.*, s.xg
    FROM events e
    LEFT JOIN shots_enriched s ON s.shot_id = e.id
    {where}
    ORDER BY e.match_id, e.index
"""


class AnalystDB:
    def __init__(self, path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(f"{path} not found: run `uv run faa ingest` first")
        self.con = duckdb.connect(str(path), read_only=True)

    def __enter__(self) -> AnalystDB:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.con.close()

    def _frame(self, sql: str, params: list[Any] | None = None) -> pl.DataFrame:
        frame = pl.from_arrow(self.con.sql(sql, params=params or []).to_arrow_table())
        assert isinstance(frame, pl.DataFrame)
        return frame

    def events(self, match_id: int | None = None) -> pl.DataFrame:
        """Events (with our model's `xg` on shots) for one match, or all matches."""
        if match_id is None:
            return self._frame(EVENTS_WITH_XG.format(where=""))
        return self._frame(EVENTS_WITH_XG.format(where="WHERE e.match_id = ?"), [match_id])

    def matches(self) -> pl.DataFrame:
        return self._frame("SELECT * FROM matches ORDER BY match_date, match_id")

    def match(self, match_id: int) -> dict[str, Any]:
        rows = self._frame("SELECT * FROM matches WHERE match_id = ?", [match_id])
        if rows.height == 0:
            raise LookupError(f"match {match_id} not in the analyst database")
        return rows.row(0, named=True)
