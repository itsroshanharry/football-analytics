import polars as pl
import pytest

from faa.models.xg.train import (
    MAIN,
    Experiment,
    season_start_year,
    select_training,
    split_by_match,
    to_pandas_features,
)


def _pool() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "match_id": [1, 1, 2, 2, 3, 4, 5, 6],
            "gender": ["male"] * 6 + ["female"] * 2,
            "season": [
                "2004/2005",
                "2004/2005",
                "2015/2016",
                "2015/2016",
                "2022",
                "2023",
                "2023",
                "2019",
            ],
            "has_360": [False, False, False, False, True, True, True, False],
        }
    )


@pytest.mark.parametrize(("season", "year"), [("2015/2016", 2015), ("2022", 2022), ("1974", 1974)])
def test_season_start_year(season: str, year: int) -> None:
    assert season_start_year(season) == year


def test_select_training_filters() -> None:
    pool = _pool()
    assert select_training(pool, MAIN).height == 6  # men only
    assert select_training(pool, Experiment("x", genders=("male", "female"))).height == 8
    assert set(select_training(pool, Experiment("x", min_season_year=2010))["match_id"]) == {
        2,
        3,
        4,
    }
    assert set(select_training(pool, Experiment("x", only_360=True))["match_id"]) == {3, 4}


def test_split_by_match_is_disjoint_and_deterministic() -> None:
    df = pl.DataFrame({"match_id": [m for m in range(100) for _ in range(5)]})
    tr, va = split_by_match(df, val_fraction=0.2)
    assert set(tr["match_id"]).isdisjoint(set(va["match_id"]))
    assert va["match_id"].n_unique() == 20 and tr.height + va.height == 500
    _, va2 = split_by_match(df, val_fraction=0.2)
    assert va2["match_id"].to_list() == va["match_id"].to_list()


def test_to_pandas_features_types() -> None:
    df = pl.DataFrame(
        {"distance": [10.0, None], "first_time": [True, False], "body_part": ["foot", "head"]}
    )
    x = to_pandas_features(df, ["distance", "first_time", "body_part"])
    assert str(x["body_part"].dtype) == "category"
    assert x["first_time"].tolist() == [1.0, 0.0]
