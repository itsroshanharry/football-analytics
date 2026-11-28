# Model card: expected goals (xG)

Data: StatsBomb. All numbers below come from [`metrics.json`](metrics.json), written by `uv run faa xg train` on 2026-11-28.

## What it does
It estimates the probability that a shot becomes a goal, from information available at the moment of the shot. Penalty-shootout kicks are excluded, and own goals are not shots.

## Model
- **Main model:** XGBoost (`xgboost_main`). Hyperparameters were fixed before training (depth 4, learning rate 0.03, subsampling 0.8). The number of trees (462) was chosen by early stopping on the validation split.
- **Baseline:** logistic regression on location, body part, shot type, technique, play pattern, assist type and situation flags (`logistic_baseline`).
- **Features** (`src/faa/models/xg/features.py`):
  - shot location (distance and goal-mouth angle);
  - body part, shot type, technique and play pattern;
  - how the shot was set up (through ball, cut-back, cross, switch, set piece, pass height and length);
  - situation flags (first-time, under pressure, one-on-one, open goal, follows a dribble, aerial won, redirect, rebound);
  - **freeze-frame geometry**: defenders and attackers inside the shooting cone, whether the keeper is in the cone, the keeper's distance from goal and from the shot line, the distance to the nearest defender, and defenders within 5 units.
- **No leakage by design:** no feature uses anything observed after the shot (end location, outcome, deflection) or StatsBomb's xG.

## Data
- **Training pool:** every StatsBomb open-data competition **except FIFA World Cup 2022**. The main model uses men's competitions only: 65,125 shots from 2,587 matches across 17 competitions. Most come from the full 2015/16 Premier League, La Liga, Serie A and Ligue 1 seasons (38,772 shots). Pre-2010 seasons contribute 5,844 shots. 99% of shots have a freeze-frame.
- **Validation:** 15% of training *matches* (9,798 shots), split by match so no match is on both sides.
- **Test set (held out):** all FIFA World Cup 2022 shots: 1,453 shots (23 penalties) and 169 goals from 64 matches. It was used once per model for scoring, never for training, tuning or feature choice. `assert_no_test_leakage` enforces this in code.

## Results on the WC 2022 test set

| Model | Log loss ↓ | Brier ↓ | ROC-AUC ↑ | ECE ↓ | Total xG (169 goals) |
|---|---|---|---|---|---|
| **Our xG (XGBoost)** | **0.2641** | **0.0761** | **0.840** | 0.013 | 161.9 |
| StatsBomb xG | 0.2715 | 0.0781 | 0.830 | 0.017 | 155.9 |
| Logistic baseline | 0.2745 | 0.0790 | 0.824 | 0.012 | 169.4 |

On non-penalty shots only (1,430 shots, 152 goals): ours 0.2597 log loss / 0.825 AUC; StatsBomb 0.2665 / 0.815.

**Is the gap real?** A bootstrap that resamples whole matches (1,000 resamples) gives these 95% intervals for "ours minus StatsBomb":
- **log loss:** −0.0071, interval **[−0.0143, +0.0001]**;
- **Brier:** −0.0019, interval **[−0.0041, +0.0002]**.

Both intervals just reach zero. **What we can claim: our xG performs on par with StatsBomb's xG on WC 2022, with a slightly better point estimate. The difference is not significant at 95%.** Against our own logistic baseline the improvement is significant: log loss −0.0103, interval [−0.0182, −0.0029].

Validation log loss (0.2642, on other competitions) matches test log loss (0.2641), so the model generalises to the tournament.

![Calibration on WC 2022](calibration.png)

All three models are well calibrated. Ours is the closest in the 0.1–0.25 range, where StatsBomb's xG under-predicts on this tournament.

## Ablations (all trained the same way, scored on the same test set)

| Change from the main model | Log loss | AUC | What it shows |
|---|---|---|---|
| (a) Add women's competitions (+29k shots) | 0.2647 | 0.840 | No gain on a men's tournament. Keep men's only. |
| (b) Drop seasons before 2010 | 0.2659 | 0.837 | No era effect. See the size-matched check below. Keep all. |
| (b2) Drop seasons before 2000 | 0.2649 | 0.838 | No era effect. See below. |
| (c1) Remove freeze-frame features | 0.2729 | 0.825 | **The largest effect.** Keeper and defender positions are worth about 0.009 log loss. |
| (c2) Train only on matches with 360 data (4.8k shots) | 0.2750 | 0.830 | Too little data. Freeze-frames already give the key geometry for every match. |
| Logistic regression with freeze-frame features | 0.2689 | 0.838 | Freeze-frames help the linear model too. XGBoost adds non-linear interactions on top. |

### Does old data help or hurt? (size-matched check)
Dropping old seasons also means training on less data, so each era ablation is compared with five "random twins". A twin drops the same number of matches, chosen at random with five different seeds.

| Dropped | Matches kept | Era ablation | Random twins (mean ± sd) | Era minus main, 95% CI |
|---|---|---|---|---|
| Before 2010 | 2,366 | 0.2659 | 0.2652 ± 0.0007 | [−0.0009, +0.0046] |
| Before 2000 | 2,552 | 0.2649 | 0.2641 ± 0.0018 | [−0.0017, +0.0034] |

Dropping old seasons scores within about one standard deviation of dropping random matches, and both intervals include zero. **There is no detectable effect of older seasons, positive or negative.** They are kept because they add data at no measurable cost. Pre-2000 data is small anyway: 35 matches and 1,204 shots, about 2% of the men's pool.

## Intended use and limits
- **Use:** shot and team xG in reports and in agent answers about WC 2022.
- **Single tournament:** the test set is one tournament (1,453 shots), so differences under about 0.007 log loss are within noise.
- **Penalties are learned from data,** not set to a constant. There are only 23 in the test set.
- **Pool coverage:** the pool is dominated by 2015/16 European leagues and Barcelona-heavy La Liga seasons. Other leagues and eras are thinly covered.
- **Event data only:** no tracking, so off-ball runs and the shooter's speed are not modelled. Freeze-frames show only the players near the shot.
- **Reproduce:**

  ```
  uv run faa xg build-data
  uv run faa xg train
  uv run faa xg score
  ```

  Training is deterministic (seed 42); a retrain gave identical results.
