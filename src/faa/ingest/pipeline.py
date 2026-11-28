"""Ingest a competition-season into the analyst database.

fetch (cached raw JSON) -> validate -> flatten -> Parquet -> DuckDB, match by match.
Downloads run a few at a time, but at most `concurrency` matches are held in memory.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, TypeVar

from faa.ingest import flatten
from faa.ingest.schema import EventIn, FrameIn, LineupIn, MatchIn, validate
from faa.ingest.source import OpenData
from faa.ingest.store import Store

T = TypeVar("T")
R = TypeVar("R")


def bounded_map(fn: Callable[[T], R], items: Iterable[T], workers: int) -> Iterator[tuple[T, R]]:
    """Like executor.map, in order, but never more than `workers` results pending."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending: deque[tuple[T, Future[R]]] = deque()
        for item in items:
            pending.append((item, pool.submit(fn, item)))
            if len(pending) >= workers:
                done_item, fut = pending.popleft()
                yield done_item, fut.result()
        while pending:
            done_item, fut = pending.popleft()
            yield done_item, fut.result()


@dataclass
class IngestReport:
    competition_id: int
    season_id: int
    matches: int = 0
    events: int = 0
    lineup_rows: int = 0
    frame_rows: int = 0
    seconds: float = 0.0
    match_ids: list[int] = field(default_factory=list)


MatchData = tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]


def fetch_match(source: OpenData, match: dict[str, Any]) -> MatchData:
    mid = match["match_id"]
    frames = source.frames(mid) if match.get("match_status_360") == "available" else []
    return source.events(mid), source.lineups(mid), frames


def load_match(store: Store, match_id: int, data: MatchData, report: IngestReport) -> None:
    events, lineups, frames = data
    validate(EventIn, events, f"events {match_id}")
    validate(LineupIn, lineups, f"lineups {match_id}")
    validate(FrameIn, frames, f"360 frames {match_id}")
    key = {"match_id": match_id}
    report.events += store.replace("events", [flatten.event_row(match_id, e) for e in events], key)
    report.lineup_rows += store.replace("lineups", flatten.lineup_rows(match_id, lineups), key)
    report.frame_rows += store.replace(
        "freeze_frames", flatten.freeze_frame_rows(match_id, frames), key
    )
    store.replace("frame_visible_areas", flatten.visible_area_rows(match_id, frames), key)
    report.matches += 1
    report.match_ids.append(match_id)


def ingest_competition(
    competition_id: int,
    season_id: int,
    *,
    source: OpenData,
    store: Store,
    concurrency: int = 4,
    only_match: int | None = None,
    progress: Callable[[str], None] = lambda msg: None,
) -> IngestReport:
    """Ingest every match of a competition-season (or just `only_match`)."""
    started = time.perf_counter()
    report = IngestReport(competition_id, season_id)
    comp = next(
        (
            c
            for c in source.competitions()
            if c["competition_id"] == competition_id and c["season_id"] == season_id
        ),
        None,
    )
    if comp is None:
        raise LookupError(f"competition {competition_id} season {season_id} not in open data")
    comp_key = {"competition_id": competition_id, "season_id": season_id}
    store.replace("competitions", [flatten.competition_row(comp)], comp_key)

    matches = source.matches(competition_id, season_id)
    validate(MatchIn, matches, f"matches {competition_id}/{season_id}")
    store.replace("matches", [flatten.match_row(m) for m in matches], comp_key)

    selected = [m for m in matches if only_match in (None, m["match_id"])]
    if only_match is not None and not selected:
        raise LookupError(f"match {only_match} not in competition {competition_id}/{season_id}")
    for i, (m, data) in enumerate(
        bounded_map(lambda m: fetch_match(source, m), selected, concurrency), start=1
    ):
        load_match(store, m["match_id"], data, report)
        progress(f"[{i}/{len(selected)}] match {m['match_id']}: {len(data[0])} events")
    store.refresh_views()
    report.seconds = time.perf_counter() - started
    return report
