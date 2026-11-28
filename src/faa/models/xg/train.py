"""Train and evaluate xG models: logistic-regression baseline and XGBoost.

Protocol (docs/METRICS.md):
- Training pool = every open-data competition except WC 2022. Validation = 15% of
  the pool's *matches* (never shots from the same match on both sides).
- Hyperparameters are fixed up front. Early stopping uses the validation split only.
- WC 2022 is the test set. It is scored once per model and never used to choose
  anything.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import polars as pl

from faa.models.xg.features import BOOLEAN, CATEGORICAL, FEATURE_SETS
from faa.models.xg.metrics import Scores, score

SEED = 42

XGB_PARAMS: dict[str, Any] = {
    "n_estimators": 3000,
    "learning_rate": 0.03,
    "max_depth": 4,
    "min_child_weight": 10,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_lambda": 1.0,
    "early_stopping_rounds": 100,
    "eval_metric": "logloss",
    "tree_method": "hist",
    "enable_categorical": True,
    "max_cat_to_onehot": 16,
    "n_jobs": 4,
}


@dataclass(frozen=True)
class Experiment:
    """Which training shots and features one model uses."""

    name: str
    model: str = "xgboost"  # or "logistic"
    feature_set: str = "freeze_frame"
    genders: tuple[str, ...] = ("male",)
    min_season_year: int | None = None
    only_360: bool = False
    # Size-matched control: keep this many randomly chosen matches (after the filters).
    keep_matches: int | None = None
    subset_seed: int = 0
    note: str = ""


def season_start_year(season: str) -> int:
    """ "2015/2016" -> 2015, "2022" -> 2022."""
    return int(season[:4])


def select_training(df: pl.DataFrame, exp: Experiment) -> pl.DataFrame:
    out = df.filter(pl.col("gender").is_in(list(exp.genders)))
    if exp.min_season_year is not None:
        years = out["season"].map_elements(season_start_year, return_dtype=pl.Int64)
        out = out.filter(years >= exp.min_season_year)
    if exp.only_360:
        out = out.filter(pl.col("has_360"))
    if exp.keep_matches is not None:
        ids = np.array(sorted(out["match_id"].unique().to_list()))
        rng = np.random.default_rng(exp.subset_seed)
        kept = rng.choice(ids, size=min(exp.keep_matches, len(ids)), replace=False)
        out = out.filter(pl.col("match_id").is_in(kept.tolist()))
    return out


def size_matched_controls(
    pool: pl.DataFrame, era: Experiment, seeds: range = range(5)
) -> list[Experiment]:
    """Random-subset twins of an era ablation: the same number of matches dropped, but
    at random. If the era model scores like its twins, the effect is data size, not era."""
    n_matches = select_training(pool, era)["match_id"].n_unique()
    return [
        replace(
            MAIN,
            name=f"{era.name}_random_twin_seed{seed}",
            keep_matches=n_matches,
            subset_seed=seed,
            note=f"Control for {era.name}: {n_matches} random matches",
        )
        for seed in seeds
    ]


def split_by_match(
    df: pl.DataFrame, val_fraction: float = 0.15, seed: int = SEED
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Deterministic train/validation split on whole matches."""
    matches = np.array(sorted(df["match_id"].unique().to_list()))
    rng = np.random.default_rng(seed)
    val_ids = set(rng.choice(matches, size=max(1, int(len(matches) * val_fraction)), replace=False))
    is_val = df["match_id"].is_in(list(val_ids))
    return df.filter(~is_val), df.filter(is_val)


def to_pandas_features(df: pl.DataFrame, features: list[str]) -> pd.DataFrame:
    """Feature matrix: categoricals as pandas `category` (XGBoost and one-hot both use it),
    booleans as 0/1, missing numeric values as NaN."""
    x = df.select(features).to_pandas()
    for c in features:
        if c in CATEGORICAL:
            x[c] = x[c].astype("category")
        elif c in BOOLEAN:
            x[c] = x[c].astype(float)
    return x


def _align_categories(train: pd.DataFrame, other: pd.DataFrame) -> pd.DataFrame:
    """Give `other` the training categories (unseen levels become NaN)."""
    other = other.copy()
    for c in train.columns:
        if isinstance(train[c].dtype, pd.CategoricalDtype):
            other[c] = pd.Categorical(other[c], categories=train[c].cat.categories)
    return other


@dataclass
class FittedModel:
    experiment: Experiment
    features: list[str]
    estimator: Any
    train_columns: pd.DataFrame  # an empty frame carrying the training dtypes
    info: dict[str, Any] = field(default_factory=dict)

    def predict(self, df: pl.DataFrame) -> np.ndarray:
        x = _align_categories(self.train_columns, to_pandas_features(df, self.features))
        return np.asarray(self.estimator.predict_proba(x)[:, 1])


def fit_logistic(train: pl.DataFrame, exp: Experiment) -> FittedModel:
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline, make_pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    features = FEATURE_SETS[exp.feature_set]
    numeric = [f for f in features if f not in CATEGORICAL]
    cats = [f for f in features if f in CATEGORICAL]
    prep = ColumnTransformer(
        [
            (
                "num",
                make_pipeline(
                    SimpleImputer(strategy="median", add_indicator=True), StandardScaler()
                ),
                numeric,
            ),
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=20), cats),
        ]
    )
    model = Pipeline([("prep", prep), ("lr", LogisticRegression(max_iter=5000, C=1.0))])
    x = to_pandas_features(train, features)
    model.fit(x, train["is_goal"].to_numpy())
    return FittedModel(exp, features, model, x.iloc[:0])


def fit_xgboost(train: pl.DataFrame, val: pl.DataFrame, exp: Experiment) -> FittedModel:
    from xgboost import XGBClassifier

    features = FEATURE_SETS[exp.feature_set]
    x_tr = to_pandas_features(train, features)
    x_va = _align_categories(x_tr, to_pandas_features(val, features))
    model = XGBClassifier(**XGB_PARAMS, random_state=SEED)
    model.fit(
        x_tr,
        train["is_goal"].to_numpy(),
        eval_set=[(x_va, val["is_goal"].to_numpy())],
        verbose=False,
    )
    return FittedModel(
        exp, features, model, x_tr.iloc[:0], {"best_iteration": int(model.best_iteration)}
    )


@dataclass
class ExperimentResult:
    experiment: Experiment
    n_train: int
    n_val: int
    validation: Scores
    test: Scores
    test_non_penalty: Scores
    info: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "experiment": asdict(self.experiment),
            "n_train": self.n_train,
            "n_val": self.n_val,
            "validation": self.validation.as_dict(),
            "test": self.test.as_dict(),
            "test_non_penalty": self.test_non_penalty.as_dict(),
            "info": self.info,
        }


def run_experiment(
    pool: pl.DataFrame, test: pl.DataFrame, exp: Experiment
) -> tuple[ExperimentResult, FittedModel, np.ndarray]:
    train_all = select_training(pool, exp)
    train, val = split_by_match(train_all)
    fitted = fit_logistic(train, exp) if exp.model == "logistic" else fit_xgboost(train, val, exp)
    p_val, p_test = fitted.predict(val), fitted.predict(test)
    non_pen = (test["shot_type"] != "penalty").to_numpy()
    y_test = test["is_goal"].to_numpy()
    result = ExperimentResult(
        exp,
        train.height,
        val.height,
        score(val["is_goal"].to_numpy(), p_val),
        score(y_test, p_test),
        score(y_test[non_pen], p_test[non_pen]),
        fitted.info,
    )
    return result, fitted, p_test


MAIN = Experiment("xgboost_main", note="Men's pool, all seasons, freeze-frame features")
BASELINE = Experiment(
    "logistic_baseline", model="logistic", feature_set="base", note="Location, body part, situation"
)

ABLATIONS = [
    replace(
        MAIN,
        name="ablation_add_women",
        genders=("male", "female"),
        note="(a) add women's competitions",
    ),
    replace(
        MAIN,
        name="ablation_2010_onwards",
        min_season_year=2010,
        note="(b) drop seasons before 2010",
    ),
    replace(
        MAIN,
        name="ablation_2000_onwards",
        min_season_year=2000,
        note="(b2) drop seasons before 2000",
    ),
    replace(
        MAIN,
        name="ablation_no_freeze_frame",
        feature_set="base",
        note="(c1) no freeze-frame features",
    ),
    replace(
        MAIN,
        name="ablation_360_matches_only",
        only_360=True,
        note="(c2) train only on matches with 360 data",
    ),
    replace(
        BASELINE,
        name="logistic_freeze_frame",
        feature_set="freeze_frame",
        note="Logistic with freeze-frame features",
    ),
]


def save_model(fitted: FittedModel, path: Path) -> None:
    import joblib

    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(fitted, path)


def load_model(path: Path) -> FittedModel:
    import joblib

    model: FittedModel = joblib.load(path)
    return model
