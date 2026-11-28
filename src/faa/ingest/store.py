"""Parquet + DuckDB storage with idempotent writes.

Each write replaces one partition (e.g. one match's events): the rows are written to
`<parquet_dir>/<table>/<partition>.parquet`, then the same key is deleted from DuckDB
and the file inserted, in one transaction. Re-running an ingest never duplicates rows.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from types import TracebackType
from typing import Any

import duckdb
import polars as pl

STR, INT, FLOAT, BOOL = pl.String, pl.Int64, pl.Float64, pl.Boolean

SCHEMAS: dict[str, dict[str, Any]] = {
    "competitions": {
        "competition_id": INT,
        "season_id": INT,
        "competition": STR,
        "season": STR,
        "country": STR,
        "gender": STR,
        "youth": BOOL,
        "international": BOOL,
        "has_360": BOOL,
    },
    "matches": {
        "match_id": INT,
        "competition_id": INT,
        "competition": STR,
        "season_id": INT,
        "season": STR,
        "match_date": STR,
        "kick_off": STR,
        "stage": STR,
        "match_week": INT,
        "home_team_id": INT,
        "home_team": STR,
        "away_team_id": INT,
        "away_team": STR,
        "home_score": INT,
        "away_score": INT,
        "stadium": STR,
        "referee": STR,
        "has_360": BOOL,
        "data_version": STR,
        "last_updated": STR,
    },
    "lineups": {
        "match_id": INT,
        "team_id": INT,
        "team": STR,
        "player_id": INT,
        "player": STR,
        "nickname": STR,
        "jersey_number": INT,
        "country": STR,
        "started": BOOL,
        "played": BOOL,
        "positions": STR,
        "cards": STR,
    },
    "events": {
        "match_id": INT,
        "id": STR,
        "index": INT,
        "period": INT,
        "timestamp": STR,
        "period_seconds": FLOAT,
        "minute": INT,
        "second": INT,
        "type": STR,
        "possession": INT,
        "possession_team_id": INT,
        "possession_team": STR,
        "play_pattern": STR,
        "team_id": INT,
        "team": STR,
        "player_id": INT,
        "player": STR,
        "position": STR,
        "location_x": FLOAT,
        "location_y": FLOAT,
        "end_x": FLOAT,
        "end_y": FLOAT,
        "end_z": FLOAT,
        "duration": FLOAT,
        "outcome": STR,
        "body_part": STR,
        "under_pressure": BOOL,
        "counterpress": BOOL,
        "off_camera": BOOL,
        "out": BOOL,
        "related_events": pl.List(STR),
        "details": STR,
    },
    "freeze_frames": {
        "match_id": INT,
        "event_id": STR,
        "teammate": BOOL,
        "actor": BOOL,
        "keeper": BOOL,
        "x": FLOAT,
        "y": FLOAT,
    },
    "frame_visible_areas": {"match_id": INT, "event_id": STR, "visible_area": pl.List(FLOAT)},
}

VIEWS = {
    "teams": """
        SELECT home_team_id AS team_id, home_team AS team FROM matches
        UNION SELECT away_team_id, away_team FROM matches""",
    "players": """
        SELECT player_id, any_value(player) AS player, any_value(nickname) AS nickname,
               any_value(country) AS country, count(*) FILTER (WHERE played) AS matches_played
        FROM lineups GROUP BY player_id""",
}


def _partition_name(key: Mapping[str, Any]) -> str:
    return "_".join(f"{k}={v}" for k, v in key.items())


class Store:
    def __init__(self, db_path: Path, parquet_dir: Path, *, memory_limit: str = "2GB") -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.parquet_dir = parquet_dir
        self.con = duckdb.connect(str(db_path))
        self.con.execute(f"SET memory_limit = '{memory_limit}'")

    def __enter__(self) -> Store:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self.con.close()

    def _exists(self, table: str) -> bool:
        q = "SELECT count(*) FROM information_schema.tables WHERE table_name = ?"
        row = self.con.execute(q, [table]).fetchone()
        return bool(row and row[0])

    def replace(self, table: str, rows: Sequence[Mapping[str, Any]], key: Mapping[str, Any]) -> int:
        """Replace the rows of `table` matching `key` with `rows`. Returns rows written."""
        return self.replace_frame(table, pl.from_dicts(list(rows), schema=SCHEMAS[table]), key)

    def _write_parquet(self, table: str, name: str, frame: pl.DataFrame) -> str:
        path = self.parquet_dir / table / f"{name}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(path)
        return f"read_parquet('{path.as_posix()}')"

    def replace_frame(self, table: str, frame: pl.DataFrame, key: Mapping[str, Any]) -> int:
        """Like `replace`, for a ready-made frame."""
        src = self._write_parquet(table, _partition_name(key), frame)
        where = " AND ".join(f'"{k}" = ?' for k in key)
        self.con.execute("BEGIN")
        try:
            if not self._exists(table):
                self.con.execute(f'CREATE TABLE "{table}" AS SELECT * FROM {src} LIMIT 0')
            self.con.execute(f'DELETE FROM "{table}" WHERE {where}', list(key.values()))
            self.con.execute(f'INSERT INTO "{table}" BY NAME SELECT * FROM {src}')
            self.con.execute("COMMIT")
        except Exception:
            self.con.execute("ROLLBACK")
            raise
        return frame.height

    def replace_table(self, table: str, frame: pl.DataFrame) -> int:
        """Rebuild a whole derived table (e.g. `shots_enriched`); its columns may change."""
        src = self._write_parquet(table, "all", frame)
        self.con.execute(f'CREATE OR REPLACE TABLE "{table}" AS SELECT * FROM {src}')
        return frame.height

    def refresh_views(self) -> None:
        for name, sql in VIEWS.items():
            self.con.execute(f'CREATE OR REPLACE VIEW "{name}" AS {sql}')

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[tuple[Any, ...]]:
        return self.con.execute(sql, list(params)).fetchall()
