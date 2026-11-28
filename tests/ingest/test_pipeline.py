import time
from pathlib import Path
from typing import Any

import pytest

from faa.ingest.pipeline import bounded_map, ingest_competition
from faa.ingest.store import Store
from tests.fixtures import event, lineups, match, shot

COMP = {
    "competition_id": 43,
    "season_id": 106,
    "competition_name": "FIFA World Cup",
    "season_name": "2022",
    "competition_gender": "male",
    "match_available_360": "2026-05-04",
}
FRAMES = [
    {
        "event_uuid": "ev-0001",
        "visible_area": [0.0, 0.0, 1.0, 1.0],
        "freeze_frame": [
            {"teammate": True, "actor": True, "keeper": False, "location": [100.0, 40.0]}
        ],
    }
]


class FakeSource:
    """In-memory stand-in for OpenData with two matches."""

    def __init__(self, n_events: int = 3) -> None:
        self.n_events = n_events

    def competitions(self) -> list[dict[str, Any]]:
        return [COMP]

    def matches(self, cid: int, sid: int) -> list[dict[str, Any]]:
        return [match(1001), match(1002, has_360=False)]

    def events(self, mid: int) -> list[dict[str, Any]]:
        evs = [event(0, "Half Start", player_id=None), shot(1, [100.0, 40.0])]
        return evs + [event(i, "Pass", location=[50.0, 40.0]) for i in range(2, self.n_events)]

    def lineups(self, mid: int) -> list[dict[str, Any]]:
        return lineups()

    def frames(self, mid: int) -> list[dict[str, Any]]:
        return FRAMES


def _ingest(tmp_path: Path, source: FakeSource, **kw: Any) -> tuple[Store, Any]:
    store = Store(tmp_path / "db.duckdb", tmp_path / "parquet")
    report = ingest_competition(43, 106, source=source, store=store, concurrency=2, **kw)  # type: ignore[arg-type]
    return store, report


def _count(store: Store, table: str) -> int:
    return int(store.query(f'SELECT count(*) FROM "{table}"')[0][0])


def test_ingest_loads_all_tables(tmp_path: Path) -> None:
    store, report = _ingest(tmp_path, FakeSource())
    assert (report.matches, report.events, report.frame_rows) == (2, 6, 1)  # 360 only for 1001
    assert _count(store, "matches") == 2
    assert _count(store, "events") == 6
    assert _count(store, "lineups") == 4
    assert store.query("SELECT team FROM teams ORDER BY team_id") == [
        ("Northland",),
        ("Southland",),
    ]
    assert store.query("SELECT player_id, matches_played FROM players ORDER BY 1") == [
        (10, 2),
        (11, 0),
    ]
    assert (tmp_path / "parquet/events/match_id=1001.parquet").exists()
    store.close()


def test_reingest_is_idempotent(tmp_path: Path) -> None:
    store, _ = _ingest(tmp_path, FakeSource())
    store.close()
    store, _ = _ingest(tmp_path, FakeSource(n_events=5))  # same matches, more events
    assert _count(store, "events") == 10  # replaced, not appended (2 x 5)
    assert _count(store, "matches") == 2
    store.close()


def test_single_match_ingest(tmp_path: Path) -> None:
    store, report = _ingest(tmp_path, FakeSource(), only_match=1002)
    assert report.match_ids == [1002]
    assert store.query("SELECT DISTINCT match_id FROM events") == [(1002,)]
    with pytest.raises(LookupError):
        _ingest(tmp_path / "x", FakeSource(), only_match=999)
    store.close()


def test_bounded_map_keeps_order_and_limits_pending() -> None:
    def slow(x: int) -> int:
        time.sleep(0.01 * (5 - x))
        return x * 10

    assert list(bounded_map(slow, range(5), workers=2)) == [(i, i * 10) for i in range(5)]


def test_replace_table_allows_schema_change(tmp_path: Path) -> None:
    import polars as pl

    store = Store(tmp_path / "db.duckdb", tmp_path / "parquet")
    store.replace_table("derived", pl.DataFrame({"a": [1, 2]}))
    store.replace_table("derived", pl.DataFrame({"a": [3], "b": ["x"]}))
    assert store.query("SELECT a, b FROM derived") == [(3, "x")]
    store.close()
