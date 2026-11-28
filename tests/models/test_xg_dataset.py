import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from faa.models.xg.dataset import (
    assert_no_test_leakage,
    build_training_pool,
    featurize,
)
from tests.fixtures import event, ff_player, match, shot


def _comp(cid: int, sid: int, gender: str = "male") -> dict[str, Any]:
    return {
        "competition_id": cid,
        "season_id": sid,
        "competition_name": f"C{cid}",
        "season_name": "2015/2016",
        "competition_gender": gender,
    }


class FakeSource:
    def __init__(self) -> None:
        self.match_calls: list[tuple[int, int]] = []

    def competitions(self) -> list[dict[str, Any]]:
        return [_comp(43, 106), _comp(2, 27), _comp(37, 4, gender="female")]

    def matches(self, cid: int, sid: int) -> list[dict[str, Any]]:
        self.match_calls.append((cid, sid))
        return [match(cid * 100 + 1, has_360=False)]

    def events(self, mid: int) -> list[dict[str, Any]]:
        ff = [ff_player(118.0, 40.0, keeper=True)]
        return [
            event(0, "Pass", location=[60.0, 40.0]),
            shot(1, [108.0, 40.0], outcome="Goal", freeze_frame=ff),
        ]

    def frames(self, mid: int) -> list[dict[str, Any]]:
        return []


def test_pool_never_includes_wc2022_and_is_resumable(tmp_path: Path) -> None:
    src = FakeSource()
    paths = build_training_pool(src, tmp_path, include_women=False)  # type: ignore[arg-type]
    assert [p.name for p in paths] == ["2_27.parquet"]
    assert (43, 106) not in src.match_calls
    build_training_pool(src, tmp_path, include_women=False)  # type: ignore[arg-type]
    assert src.match_calls == [(2, 27)]  # second run skipped the finished file
    df = pl.read_parquet(paths[0])
    assert df.height == 1 and df["is_goal"].to_list() == [True]


def test_corrupt_360_file_is_skipped_not_fatal(tmp_path: Path) -> None:
    class Corrupt360(FakeSource):
        def matches(self, cid: int, sid: int) -> list[dict[str, Any]]:
            return [match(cid * 100 + 1, has_360=True)]

        def frames(self, mid: int) -> list[dict[str, Any]]:
            raise json.JSONDecodeError("bad", "doc", 0)

    warnings: list[str] = []
    paths = build_training_pool(
        Corrupt360(), tmp_path, include_women=False, progress=warnings.append
    )  # type: ignore[arg-type]
    df = pl.read_parquet(paths[0])
    assert df.height == 1 and df["has_360"].to_list() == [False]
    assert any("unreadable 360" in w for w in warnings)


def test_featurize_adds_feature_columns(tmp_path: Path) -> None:
    paths = build_training_pool(FakeSource(), tmp_path)  # type: ignore[arg-type]
    feats = featurize(pl.concat([pl.read_parquet(p) for p in paths]))
    assert feats.height == 2  # men's + women's competition
    assert {"distance", "angle", "ff_gk_dist_goal", "is_goal", "gender"} <= set(feats.columns)
    assert {"team_id", "player_id", "period", "minute"} <= set(feats.columns)
    assert feats["distance"].to_list() == [12.0, 12.0]


def test_leakage_guard() -> None:
    train = pl.DataFrame({"competition_id": [2], "season_id": [27], "match_id": [1]})
    test = pl.DataFrame({"competition_id": [43], "season_id": [106], "match_id": [9]})
    assert_no_test_leakage(train, test)
    with pytest.raises(AssertionError, match="leakage"):
        assert_no_test_leakage(pl.concat([train, test]), test)
