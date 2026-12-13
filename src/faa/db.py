"""Read-only access to the analyst database, returning Polars frames for the metrics.

This is the only place metrics get their data from. The metric functions themselves
stay pure: no I/O, no LLM calls.
"""

from __future__ import annotations

from pathlib import Path
from types import TracebackType
from typing import Any

import duckdb
import polars as pl

# Our model's xG on shots, and the player's common name ("Lionel Messi" rather than
# StatsBomb's full "Lionel Andrés Messi Cuccittini") for chart labels.
EVENTS_WITH_XG = """
    SELECT e.*, s.xg, l.nickname AS player_nickname
    FROM events e
    LEFT JOIN shots_enriched s ON s.shot_id = e.id
    LEFT JOIN lineups l ON l.match_id = e.match_id AND l.player_id = e.player_id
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

    def frame(self, sql: str, params: list[Any] | None = None) -> pl.DataFrame:
        """Run a read-only query and return a Polars frame (parameters bound, never inlined)."""
        frame = pl.from_arrow(self.con.sql(sql, params=params or []).to_arrow_table())
        assert isinstance(frame, pl.DataFrame)
        return frame

    def events(self, match_id: int | None = None) -> pl.DataFrame:
        """Events (with our model's `xg` on shots) for one match, or all matches."""
        if match_id is None:
            return self.frame(EVENTS_WITH_XG.format(where=""))
        return self.frame(EVENTS_WITH_XG.format(where="WHERE e.match_id = ?"), [match_id])

    def matches(self) -> pl.DataFrame:
        return self.frame("SELECT * FROM matches ORDER BY match_date, match_id")

    def match(self, match_id: int) -> dict[str, Any]:
        rows = self.frame("SELECT * FROM matches WHERE match_id = ?", [match_id])
        if rows.height == 0:
            raise LookupError(f"match {match_id} not in the analyst database")
        return rows.row(0, named=True)
