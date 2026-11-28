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
Phase 1. Model card, WC 2022 held-out evaluation vs StatsBomb xG, calibration plot and distribution-shift ablations go here.

## Basic stats, pass networks, pressing, xT, set pieces
Phase 2.
