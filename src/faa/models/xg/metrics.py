"""Evaluation metrics for probabilistic shot models (pure, numpy only).

Log loss and Brier score (lower is better), ROC-AUC (higher is better), expected
calibration error, and a match-level bootstrap for comparing two models on the
same shots.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

EPS = 1e-15


def log_loss(y: ArrayLike, p: ArrayLike) -> float:
    y_, p_ = np.asarray(y, float), np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return float(-np.mean(y_ * np.log(p_) + (1 - y_) * np.log(1 - p_)))


def brier(y: ArrayLike, p: ArrayLike) -> float:
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


def roc_auc(y: ArrayLike, p: ArrayLike) -> float:
    """Probability a random goal gets a higher score than a random non-goal (ties = 0.5)."""
    y_, p_ = np.asarray(y, bool), np.asarray(p, float)
    pos, neg = p_[y_], p_[~y_]
    if not len(pos) or not len(neg):
        return float("nan")
    order = np.argsort(np.concatenate([pos, neg]), kind="mergesort")
    ranks = np.empty(len(order))
    ranks[order] = np.arange(1, len(order) + 1)
    # Average ranks over ties.
    values = np.concatenate([pos, neg])
    for v in np.unique(values):
        tied = values == v
        if tied.sum() > 1:
            ranks[tied] = ranks[tied].mean()
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


@dataclass(frozen=True)
class CalibrationBins:
    mean_predicted: list[float]
    observed_rate: list[float]
    count: list[int]


def calibration_bins(y: ArrayLike, p: ArrayLike, n_bins: int = 10) -> CalibrationBins:
    """Shots grouped by predicted-probability quantile (equal-count bins)."""
    y_, p_ = np.asarray(y, float), np.asarray(p, float)
    order = np.argsort(p_, kind="mergesort")
    groups = np.array_split(order, n_bins)
    groups = [g for g in groups if len(g)]
    return CalibrationBins(
        [float(p_[g].mean()) for g in groups],
        [float(y_[g].mean()) for g in groups],
        [len(g) for g in groups],
    )


def expected_calibration_error(y: ArrayLike, p: ArrayLike, n_bins: int = 10) -> float:
    """Shot-weighted mean |observed goal rate - mean prediction| over equal-count bins."""
    b = calibration_bins(y, p, n_bins)
    total = sum(b.count)
    return float(
        sum(
            n * abs(o - m)
            for m, o, n in zip(b.mean_predicted, b.observed_rate, b.count, strict=True)
        )
        / total
    )


@dataclass(frozen=True)
class Scores:
    n_shots: int
    goals: int
    xg_total: float
    log_loss: float
    brier: float
    roc_auc: float
    ece: float

    def as_dict(self) -> dict[str, float | int]:
        return asdict(self)


def score(y: ArrayLike, p: ArrayLike) -> Scores:
    y_, p_ = np.asarray(y, float), np.asarray(p, float)
    return Scores(
        n_shots=len(y_),
        goals=int(y_.sum()),
        xg_total=float(p_.sum()),
        log_loss=log_loss(y_, p_),
        brier=brier(y_, p_),
        roc_auc=roc_auc(y_, p_),
        ece=expected_calibration_error(y_, p_),
    )


def bootstrap_diff(
    y: ArrayLike,
    p_a: ArrayLike,
    p_b: ArrayLike,
    groups: ArrayLike,
    *,
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, dict[str, float]]:
    """95% CI of (model A - model B) for log loss and Brier, resampling whole matches
    (shots within a match are not independent). Negative means A is better."""
    y_, a, b = np.asarray(y, float), np.asarray(p_a, float), np.asarray(p_b, float)
    g = np.asarray(groups)
    ids = np.unique(g)
    index_by_group: dict[object, NDArray[np.intp]] = {k: np.flatnonzero(g == k) for k in ids}
    rng = np.random.default_rng(seed)
    diffs: dict[str, list[float]] = {"log_loss": [], "brier": []}
    for _ in range(n_boot):
        idx = np.concatenate([index_by_group[k] for k in rng.choice(ids, size=len(ids))])
        diffs["log_loss"].append(log_loss(y_[idx], a[idx]) - log_loss(y_[idx], b[idx]))
        diffs["brier"].append(brier(y_[idx], a[idx]) - brier(y_[idx], b[idx]))
    return {
        k: {
            "mean": float(np.mean(v)),
            "ci_low": float(np.percentile(v, 2.5)),
            "ci_high": float(np.percentile(v, 97.5)),
        }
        for k, v in diffs.items()
    }
