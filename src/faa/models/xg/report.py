"""Run the full xG evaluation and write its artefacts.

Outputs:
- `artifacts/xg/*.joblib`: fitted models (git-ignored; used for inference).
- `docs/models/xg/metrics.json`: every number in the model card.
- `docs/models/xg/calibration.png`: reliability diagram on the WC 2022 test set.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from faa.models.xg.dataset import assert_no_test_leakage, featurize
from faa.models.xg.metrics import bootstrap_diff, calibration_bins, score
from faa.models.xg.train import (
    ABLATIONS,
    BASELINE,
    MAIN,
    XGB_PARAMS,
    run_experiment,
    save_model,
    size_matched_controls,
)


def load_features(contexts: list[Path], cache: Path, rebuild: bool = False) -> pl.DataFrame:
    """Featurised shots, cached as Parquet (features are pure, so the cache is safe)."""
    if cache.exists() and not rebuild:
        return pl.read_parquet(cache)
    df = featurize(pl.concat([pl.read_parquet(p) for p in contexts], how="vertical_relaxed"))
    cache.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(cache)
    return df


def calibration_plot(y: np.ndarray, preds: dict[str, np.ndarray], path: Path) -> dict[str, Any]:
    """Reliability diagram; returns the plotted data too."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from faa.attribution import add_attribution

    data = {name: calibration_bins(y, p, n_bins=10).__dict__ for name, p in preds.items()}
    fig, ax = plt.subplots(figsize=(6.5, 6.5))
    ax.plot(
        [0, 1], [0, 1], color="#999999", linestyle="--", linewidth=1, label="Perfect calibration"
    )
    for (name, bins), marker in zip(data.items(), "osd^", strict=False):
        ax.plot(bins["mean_predicted"], bins["observed_rate"], marker=marker, label=name)
    ax.set(
        xlim=(0, 0.8),
        ylim=(0, 0.8),
        xlabel="Mean predicted xG (10 equal-count bins)",
        ylabel="Observed goal rate",
        title="xG calibration: FIFA World Cup 2022 (held-out test set)",
    )
    ax.legend(loc="upper left", frameon=False)
    fig.subplots_adjust(bottom=0.14)
    add_attribution(fig)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return data


def run_all(
    train_contexts: list[Path],
    test_contexts: Path,
    *,
    cache_dir: Path,
    artifacts_dir: Path,
    docs_dir: Path,
    rebuild_features: bool = False,
    progress: Callable[[str], None] = lambda msg: None,
) -> dict[str, Any]:
    pool = load_features(train_contexts, cache_dir / "train_features.parquet", rebuild_features)
    test = load_features([test_contexts], cache_dir / "test_features.parquet", rebuild_features)
    assert_no_test_leakage(pool, test)
    n_matches = pool["match_id"].n_unique()
    progress(f"Pool: {pool.height} shots from {n_matches} matches; test: {test.height} shots")

    y = test["is_goal"].to_numpy()
    groups = test["match_id"].to_numpy()
    sb = test["statsbomb_xg"].to_numpy()
    non_pen = (test["shot_type"] != "penalty").to_numpy()
    results: dict[str, Any] = {
        "statsbomb_xg": {
            "test": score(y, sb).as_dict(),
            "test_non_penalty": score(y[non_pen], sb[non_pen]).as_dict(),
        }
    }
    preds: dict[str, np.ndarray] = {}
    for exp in [MAIN, BASELINE, *ABLATIONS]:
        result, fitted, p_test = run_experiment(pool, test, exp)
        results[exp.name] = result.as_dict()
        preds[exp.name] = p_test
        progress(
            f"{exp.name}: test log loss {result.test.log_loss:.4f}, AUC {result.test.roc_auc:.3f}"
        )
        if exp in (MAIN, BASELINE):
            save_model(fitted, artifacts_dir / f"{exp.name}.joblib")

    # Era ablations vs random twins: separates "older football" from "less data".
    era_controls: dict[str, Any] = {}
    for era in [a for a in ABLATIONS if a.min_season_year is not None]:
        twins = size_matched_controls(pool, era)
        twin_scores = [run_experiment(pool, test, t)[0].test.log_loss for t in twins]
        era_ll = results[era.name]["test"]["log_loss"]
        era_controls[era.name] = {
            "matches_kept": twins[0].keep_matches,
            "era_log_loss": era_ll,
            "random_twin_log_losses": twin_scores,
            "random_twin_mean": float(np.mean(twin_scores)),
            "random_twin_sd": float(np.std(twin_scores, ddof=1)),
            "era_minus_main_bootstrap": bootstrap_diff(
                y, preds[era.name], preds[MAIN.name], groups
            ),
        }
        progress(
            f"{era.name}: {era_ll:.4f} vs random twins {np.mean(twin_scores):.4f} "
            f"(sd {np.std(twin_scores, ddof=1):.4f})"
        )

    comparisons = {
        "xgboost_main_minus_statsbomb": bootstrap_diff(y, preds[MAIN.name], sb, groups),
        "xgboost_main_minus_logistic_baseline": bootstrap_diff(
            y, preds[MAIN.name], preds[BASELINE.name], groups
        ),
    }
    calibration = calibration_plot(
        y,
        {
            "Our xG (XGBoost)": preds[MAIN.name],
            "Logistic baseline": preds[BASELINE.name],
            "StatsBomb xG": sb,
        },
        docs_dir / "calibration.png",
    )
    report = {
        "test_set": "FIFA World Cup 2022 (competition 43, season 106), shootouts excluded",
        "pool": {
            "shots": pool.height,
            "matches": pool["match_id"].n_unique(),
            "by_gender": dict(pool.group_by("gender").len().iter_rows()),
        },
        "xgb_params": XGB_PARAMS,
        "results": results,
        "comparisons_bootstrap_95ci": comparisons,
        "era_controls": era_controls,
        "calibration_bins": calibration,
    }
    docs_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=2) + "\n"
    (docs_dir / "metrics.json").write_text(text, encoding="utf-8")
    return report


def score_shots_table(model_path: Path, test_features: pl.DataFrame) -> pl.DataFrame:
    """`shots_enriched` rows for the analyst database: meta, features and both xG values."""
    from faa.models.xg.train import load_model

    model = load_model(model_path)
    return test_features.with_columns(pl.Series("xg", model.predict(test_features)))
