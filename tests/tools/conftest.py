"""An invented analyst database for tool tests, built through the real ingest pipeline."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from faa.db import AnalystDB
from faa.ingest.pipeline import ingest_competition
from faa.ingest.store import Store
from faa.tools.context import ToolContext
from tests.fixtures import AWAY, HOME, event
from tests.ingest.test_pipeline import FakeSource
from tests.models.test_xt_fit import _fit

N_EVENTS = 160  # Half Start + 1 shot + 158 passes per match: more than MAX_EVENT_IDS


class ToolSource(FakeSource):
    """Like a real match: both teams have a Starting XI event, and event IDs are unique
    across matches (StatsBomb IDs are UUIDs)."""

    def events(self, mid: int) -> list[dict[str, Any]]:
        lineup = [
            event(-2, "Starting XI", team=HOME, player_id=None, tactics={"formation": 442}),
            event(-1, "Starting XI", team=AWAY, player_id=None, tactics={"formation": 433}),
        ]
        return [{**e, "id": f"{mid}-{e['id']}"} for e in lineup + super().events(mid)]


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[ToolContext]:
    db_path = tmp_path / "analyst.duckdb"
    store = Store(db_path, tmp_path / "parquet")
    ingest_competition(43, 106, source=ToolSource(N_EVENTS), store=store, concurrency=2)  # type: ignore[arg-type]
    store.replace_table(
        "shots_enriched",
        pl.DataFrame({"shot_id": ["1001-ev-0001"], "match_id": [1001], "xg": [0.3]}),
    )
    store.close()
    context = ToolContext(AnalystDB(db_path), _fit(), tmp_path / "charts")
    yield context
    context.db.con.close()
