"""Moves and shots for fitting xT, from men's international tournaments other than
WC 2022 (the product scope stays held out, as for xG; CLAUDE.md rule 9)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import polars as pl

from faa.config import WC2022_COMPETITION_ID, WC2022_SEASON_ID
from faa.ingest.pipeline import bounded_map
from faa.ingest.schema import EventIn, validate
from faa.ingest.source import OpenData

# Set-piece restarts are not open-play threat: a corner delivered into the box would
# otherwise dominate (docs/FINDINGS.md). Shared with faa.metrics.xt.
SET_PIECE_PASS_TYPES = ("Corner", "Free Kick", "Throw-in", "Goal Kick", "Kick Off")

# (competition_id, season_id): WC 2018, Euro 2020, Euro 2024, Copa America 2024, AFCON 2023.
XT_COMPETITIONS = [(43, 3), (55, 43), (55, 282), (223, 282), (1267, 107)]


def match_actions(
    match_id: int, events: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(moves, shots) from one match's raw events, open play only. Moves are passes and
    carries with an end location, excluding set-piece passes; a pass succeeds when
    StatsBomb records no outcome, and a carry always does. Shots exclude penalties,
    direct free kicks, corners and shootouts."""
    moves, shots = [], []
    for e in events:
        if e["period"] >= 5 or "location" not in e:
            continue
        kind = e["type"]["name"]
        if kind in ("Pass", "Carry"):
            body = e["pass" if kind == "Pass" else "carry"]
            if "end_location" not in body:
                continue
            if (body.get("type") or {}).get("name") in SET_PIECE_PASS_TYPES:
                continue
            moves.append(
                {
                    "match_id": match_id,
                    "type": kind,
                    "start_x": float(e["location"][0]),
                    "start_y": float(e["location"][1]),
                    "end_x": float(body["end_location"][0]),
                    "end_y": float(body["end_location"][1]),
                    "success": kind == "Carry" or "outcome" not in body,
                }
            )
        elif kind == "Shot" and e["shot"]["type"]["name"] == "Open Play":
            shots.append(
                {
                    "match_id": match_id,
                    "x": float(e["location"][0]),
                    "y": float(e["location"][1]),
                    "goal": e["shot"]["outcome"]["name"] == "Goal",
                }
            )
    return moves, shots


def build_xt_data(
    source: OpenData,
    out_dir: Path,
    competitions: list[tuple[int, int]] = XT_COMPETITIONS,
    *,
    concurrency: int = 6,
    progress: Callable[[str], None] = lambda msg: None,
) -> tuple[Path, Path]:
    if (WC2022_COMPETITION_ID, WC2022_SEASON_ID) in competitions:
        raise ValueError("WC 2022 is held out and must not be used to fit xT")
    moves: list[dict[str, Any]] = []
    shots: list[dict[str, Any]] = []
    for cid, sid in competitions:
        matches = source.matches(cid, sid)
        for m, events in bounded_map(lambda m: source.events(m["match_id"]), matches, concurrency):
            validate(
                EventIn,
                [e for e in events if e["type"]["name"] == "Shot"],
                f"shots {m['match_id']}",
            )
            mv, sh = match_actions(m["match_id"], events)
            moves += mv
            shots += sh
        progress(
            f"{cid}/{sid}: {len(matches)} matches, {len(moves)} moves and {len(shots)} shots so far"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    moves_path, shots_path = out_dir / "moves.parquet", out_dir / "shots.parquet"
    pl.from_dicts(moves).write_parquet(moves_path)
    pl.from_dicts(shots).write_parquet(shots_path)
    return moves_path, shots_path
