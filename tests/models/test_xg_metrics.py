import math

import numpy as np
import pytest

from faa.models.xg.metrics import (
    bootstrap_diff,
    brier,
    calibration_bins,
    expected_calibration_error,
    log_loss,
    roc_auc,
    score,
)


def test_log_loss_and_brier_hand_computed() -> None:
    y, p = [1, 0], [0.8, 0.4]
    assert log_loss(y, p) == pytest.approx(-(math.log(0.8) + math.log(0.6)) / 2)
    assert brier(y, p) == pytest.approx((0.2**2 + 0.4**2) / 2)


def test_roc_auc_hand_computed_with_ties() -> None:
    assert roc_auc([1, 1, 0, 0], [0.9, 0.8, 0.3, 0.1]) == 1.0
    assert roc_auc([1, 1, 0, 0], [0.1, 0.3, 0.8, 0.9]) == 0.0
    # Pairs (pos, neg): (0.5,0.5)=0.5, (0.5,0.2)=1, (0.9,0.5)=1, (0.9,0.2)=1 -> 3.5/4
    assert roc_auc([1, 1, 0, 0], [0.5, 0.9, 0.5, 0.2]) == pytest.approx(0.875)
    assert math.isnan(roc_auc([1, 1], [0.2, 0.3]))


def test_calibration_and_ece() -> None:
    y = [0, 0, 1, 1]
    p = [0.0, 0.0, 1.0, 1.0]
    assert expected_calibration_error(y, p, n_bins=2) == 0.0
    b = calibration_bins([0, 1, 0, 1], [0.1, 0.1, 0.9, 0.9], n_bins=2)
    assert b.mean_predicted == pytest.approx([0.1, 0.9])
    assert b.observed_rate == pytest.approx([0.5, 0.5])
    assert expected_calibration_error(
        [0, 1, 0, 1], [0.1, 0.1, 0.9, 0.9], n_bins=2
    ) == pytest.approx(0.4)


def test_score_bundle() -> None:
    s = score([1, 0, 0, 1], [0.7, 0.2, 0.1, 0.6])
    assert (s.n_shots, s.goals) == (4, 2)
    assert s.xg_total == pytest.approx(1.6)
    assert s.roc_auc == 1.0


def test_bootstrap_prefers_the_better_model() -> None:
    rng = np.random.default_rng(0)
    y = rng.random(2000) < 0.1
    good = np.where(y, 0.6, 0.05)
    bad = np.full(2000, 0.1)
    groups = np.repeat(np.arange(100), 20)
    d = bootstrap_diff(y, good, bad, groups, n_boot=200)
    assert d["log_loss"]["ci_high"] < 0 and d["brier"]["ci_high"] < 0
