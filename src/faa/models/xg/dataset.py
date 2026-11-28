"""Shot datasets for the xG model.

- Training pool: shots from every StatsBomb open-data competition except FIFA World
  Cup 2022, one Parquet file per competition-season (resumable).
- Test set: all FIFA World Cup 2022 shots. They are never used for training or
  tuning (CLAUDE.md rule 9); `assert_no_test_leakage` enforces it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import polars as pl

from faa.config import WC2022_COMPETITION_ID, WC2022_SEASON_ID
from faa.ingest.pipeline import bounded_map
from faa.ingest.schema import EventIn, validate
from faa.ingest.source import OpenData
from faa.models.xg.contexts import shot_contexts
from faa.models.xg.features import shot_features

TEST_SET = (WC2022_COMPETITION_ID, WC2022_SEASON_ID)

CONTEXT_SCHEMA = {
    "shot_id": pl.String,
    "match_id": pl.Int64,
    "competition_id": pl.Int64,
    "season_id": pl.Int64,
    "competition": pl.String,
    "season": pl.String,
    "gender": pl.String,
    "match_date": pl.String,
    "has_360": pl.Boolean,
    "period": pl.Int64,
    "minute": pl.Int64,
    "team_id": pl.Int64,
    "player_id": pl.Int64,
    "is_goal": pl.Boolean,
    "statsbomb_xg": pl.Float64,
    "shot_json": pl.String,
    "key_pass_json": pl.String,
    "previous_json": pl.String,
    "frame_360_json": pl.String,
}


def competition_shots(
    comp: dict[str, Any],
    source: OpenData,
    *,
    concurrency: int = 6,
    progress: Callable[[str], None] = lambda msg: None,
) -> pl.DataFrame:
    """Shot contexts for every match of one competition-season."""
    cid, sid = comp["competition_id"], comp["season_id"]
    matches = source.matches(cid, sid)

    def fetch(m: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        mid = m["match_id"]
        frames: list[dict[str, Any]] = []
        if m.get("match_status_360") == "available":
            try:
                frames = source.frames(mid)
            except json.JSONDecodeError:
                # 360 is optional context for training. Some upstream files are corrupt
                # (e.g. 3845506 contains NUL bytes); keep the shots, mark them non-360.
                progress(f"WARNING: unreadable 360 file for match {mid}; treated as no 360")
        return source.events(mid), frames

    rows: list[dict[str, Any]] = []
    for m, (events, frames) in bounded_map(fetch, matches, concurrency):
        shots = [e for e in events if e["type"]["name"] == "Shot"]
        validate(EventIn, shots, f"shots in match {m['match_id']}")
        rows += shot_contexts(m, comp, events, frames)
    name = f"{comp['competition_name']} {comp['season_name']}"
    progress(f"{name}: {len(matches)} matches, {len(rows)} shots")
    return pl.from_dicts(rows, schema=CONTEXT_SCHEMA)


def _write(frame: pl.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    frame.write_parquet(tmp)
    tmp.replace(path)  # atomic: a crash never leaves a half-written file


def build_training_pool(
    source: OpenData,
    out_dir: Path,
    *,
    include_women: bool = True,
    concurrency: int = 6,
    progress: Callable[[str], None] = lambda msg: None,
) -> list[Path]:
    """Write one Parquet file per competition-season. Existing files are skipped."""
    comps = [
        c
        for c in source.competitions()
        if (c["competition_id"], c["season_id"]) != TEST_SET
        and (include_women or c.get("competition_gender") == "male")
    ]
    written = []
    for i, comp in enumerate(comps, start=1):
        path = out_dir / f"{comp['competition_id']}_{comp['season_id']}.parquet"
        if not path.exists():
            progress(
                f"[{i}/{len(comps)}] downloading {comp['competition_name']} {comp['season_name']}"
            )
            _write(
                competition_shots(comp, source, concurrency=concurrency, progress=progress), path
            )
        written.append(path)
    return written


def build_test_set(source: OpenData, out_path: Path) -> Path:
    comp = next(
        c for c in source.competitions() if (c["competition_id"], c["season_id"]) == TEST_SET
    )
    _write(competition_shots(comp, source), out_path)
    return out_path


def assert_no_test_leakage(train: pl.DataFrame, test: pl.DataFrame) -> None:
    """Fail if any WC 2022 shot or match appears in the training data."""
    in_train = train.filter(
        (pl.col("competition_id") == TEST_SET[0]) & (pl.col("season_id") == TEST_SET[1])
    )
    overlap = set(train["match_id"]) & set(test["match_id"])
    if in_train.height or overlap:
        raise AssertionError(
            f"Test-set leakage: {in_train.height} WC 2022 rows and {len(overlap)} "
            "shared matches in the training data"
        )


def featurize(contexts: pl.DataFrame) -> pl.DataFrame:
    """Context rows -> meta columns + one column per feature."""
    meta = contexts.select(
        "shot_id",
        "match_id",
        "competition_id",
        "season_id",
        "competition",
        "season",
        "gender",
        "match_date",
        "has_360",
        "period",
        "minute",
        "team_id",
        "player_id",
        "is_goal",
        "statsbomb_xg",
    )
    feats = [
        shot_features(
            json.loads(r["shot_json"]),
            json.loads(r["key_pass_json"]) if r["key_pass_json"] else None,
            json.loads(r["previous_json"]),
        )
        for r in contexts.select("shot_json", "key_pass_json", "previous_json").iter_rows(
            named=True
        )
    ]
    return pl.concat([meta, pl.from_dicts(feats, infer_schema_length=None)], how="horizontal")
