# Metrics

Every metric in `src/faa/metrics` and every trained model gets an entry here (CLAUDE.md rule 4). Template:

```
## <metric name>
- **Function:** `faa.metrics.<module>.<function>`
- **Definition:** what it measures, in one or two sentences.
- **Formula:** exact computation, including filters (match_id, team, player, period, minute_from, minute_to, zone).
- **Edge cases:** own goals, penalties, extra time, shoot-outs, empty windows, substitutions...
- **Validation:** fixture tests (hand-computed) + regression matches (values checked by hand once, then frozen).
```

## xG model
- **Function:** `faa.models.xg.train.FittedModel.predict`, on features from `faa.models.xg.features.shot_features`. Stored per shot in `shots_enriched.xg`.
- **Definition:** the probability that a shot (penalty shootouts excluded) becomes a goal, given what is known at the moment of the shot.
- **Formula:** XGBoost classifier on shot location (distance and goal-mouth angle), body part, shot type, technique, play pattern, assist type, situation flags and freeze-frame geometry (defenders and keeper relative to the shooting cone). The feature definitions are in `features.py`, with hand-computed geometry tests.
- **Edge cases:**
  - Shootout kicks (period 5) are excluded.
  - Own goals are not shots.
  - Penalties have no freeze-frame (those features are missing, which XGBoost handles natively).
  - Unseen category levels are treated as missing.
- **Validation:** trained on 65,125 men's shots from 2,587 matches in other competitions; tested once on the held-out WC 2022 shots (1,453).

  | | Log loss | Brier | AUC |
  |---|---|---|---|
  | Our xG | 0.2641 | 0.0761 | 0.840 |
  | StatsBomb xG | 0.2715 | 0.0781 | 0.830 |

  The match-bootstrap 95% interval for the log-loss difference is [−0.0143, +0.0001]: on par with StatsBomb's xG, not significantly better.
- **Ablations:**
  - Freeze-frame features are the largest gain (0.009 log loss).
  - Adding women's data doesn't help.
  - Dropping pre-2010 or pre-2000 seasons scores the same as dropping the same number of random matches, so there is no era effect.
  - Training on 360 matches only is worse (too little data).
- **Full details:** [models/xg/MODEL_CARD.md](models/xg/MODEL_CARD.md) and [models/xg/metrics.json](models/xg/metrics.json).

## Basic stats, pass networks, pressing, xT, set pieces
Phase 2.
