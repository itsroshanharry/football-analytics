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

## Conventions for every metric

- **Signature:** `(events, EventFilter) -> MetricResult`. Every metric is a pure function on a frame shaped like the `events` table. `AnalystDB.events` (`src/faa/db.py`) loads that frame and joins our xG and lineup nicknames; it's the only I/O the metrics use.
- **The result:** `MetricResult` carries `values` (usually per team; sometimes per player or per routine), `unit`, the `filters` used, the `event_ids` behind the number (provenance, CLAUDE.md rule 2) and `details` (counts and breakdowns).
- **Filters:** `match_id`, `team`, `player`, `period`, `minute_from` (inclusive), `minute_to` (exclusive), `zone`. Penalty shootouts (period 5) are always excluded.
- **Minutes:**
  - **In filters:** `minute` is StatsBomb's *elapsed* minute, and it keeps counting through stoppage and extra time. So 0–30 means "the first 30 minutes", and minute 92 means 90+3.
  - **In charts:** labels show the match clock, which is elapsed + 1. A goal at 22:15 is 23', matching official reports.
- **Coordinates:**
  - **Frame:** 120 × 80, in the acting team's frame (attacking x = 120). See DATA_DICTIONARY.md.
  - **Zones:** `defensive_third` x < 40, `middle_third` 40–80, `final_third` x ≥ 80, `own_half` x < 60, `opp_half` x ≥ 60, `box` x ≥ 102 and 18 ≤ y ≤ 62.
- **Every team present:** a team with no events in the window gets 0, not a missing key. Rates with a zero denominator are `None`.
- **Validation:**
  - **Hand-computed fixtures:** every metric has tests on small invented fixtures (`tests/metrics/`).
  - **Real-match regression:** `tests/regression/test_real_matches.py` freezes values for the final, Argentina 1–2 Saudi Arabia and Morocco 0–0 Spain. Goals match the official scores; shots, xG, passes and corners match independent SQL. These tests skip without the local database.

---

## shots / shots_on_target
- **Function:** `faa.metrics.basic.shots`, `shots_on_target`.
- **Definition:** shot attempts, and those on target.
- **Formula:** count of `type = 'Shot'` in the window. On target means outcome is `Goal`, `Saved` or `Saved To Post`. StatsBomb's `Saved Off Target` is a save of an off-target shot, so it doesn't count.
- **Edge cases:** shootout kicks are excluded.
- **Validation:** fixtures; regression. The final was 20–10, matching SQL.

## goals
- **Function:** `faa.metrics.basic.goals`.
- **Definition:** goals scored. Own goals are credited to the team that benefited.
- **Formula:** `Shot` with outcome `Goal`, plus `Own Goal For` events. `details.own_goals_included` counts the own goals.
- **Edge cases:** shootouts are excluded, so the final is 3–3.
- **Validation:** equals the official score in all 64 WC 2022 matches; regression test.

## xg
- **Function:** `faa.metrics.basic.xg(..., source="model" | "statsbomb")`.
- **Definition:** total expected goals from our model (`shots_enriched.xg`) or from StatsBomb's.
- **Formula:** sum of shot xG in the window. `details.non_penalty_xg` excludes penalties.
- **Validation:** fixtures; regression. The final was 3.106–2.2325, matching SQL over `shots_enriched`.

## xg_timeline
- **Function:** `faa.metrics.basic.xg_timeline`.
- **Definition:** cumulative xG after each shot, per team.
- **Formula:** shots ordered by period and time, with a running sum per team. `details.points` lists team, minute, xG, cumulative xG, goal flag, player and event ID.
- **Validation:** fixture (0.6 → 0.7 → 1.5). The chart's totals equal the metric's.

## passes / pass_completion
- **Function:** `faa.metrics.basic.passes`, `pass_completion`.
- **Definition:** passes attempted, passes completed and completion %.
- **Formula:**
  - **Attempted:** `type = 'Pass'`.
  - **Completed:** a pass whose `outcome` is null. StatsBomb records an outcome only for failures (Incomplete, Out, Offside, Unknown, Injury Clearance).
- **Validation:** fixtures (75% and 50%); regression. The final was 693/560 and 570/434, matching SQL.

## possession_share
- **Function:** `faa.metrics.basic.possession_share`.
- **Definition:** possession % as **pass share**: a team's passes ÷ all passes in the window. This is the same convention FBref uses.
- **Formula:** both teams are always counted, even when the filter names one.
- **Edge cases:** if there are no passes in the window, the value is `None`.
- **Validation:** fixture (66.7 / 33.3); regression: Morocco 25.5, Spain 74.5.

## ppda
- **Function:** `faa.metrics.pressing.ppda`.
- **Definition:** Passes Allowed Per Defensive Action. Lower means a more intense press.
- **Formula:** opponent passes in their own defensive 60% (x ≤ 72 in *their* frame), divided by this team's defensive actions in its attacking 60% (x ≥ 48 in *its* frame). Defensive actions are:
  - tackles (`Duel` of type Tackle);
  - interceptions;
  - fouls committed;
  - failed challenges (`Dribbled Past`).
- **Edge cases:**
  - If the team made no qualifying action, the value is `None`.
  - Zone filters don't apply, because the zones are part of the definition.
- **Validation:** fixture (3 ÷ 2 = 1.5); regression: the final 9.77 / 11.73, Morocco v Spain 31.14 / 11.07.

## pressures
- **Function:** `faa.metrics.pressing.pressures`.
- **Definition:** `Pressure` events per team.
- **Breakdowns:**
  - **`details.by_third`:** a split by third.
  - **`details.counterpressures`:** pressures StatsBomb flags `counterpress` (within 5 s of an open-play turnover).
- **Validation:** fixture; regression. The final was 167 / 194.

## counterpress_regains
- **Function:** `faa.metrics.pressing.counterpress_regains(..., window_s=5)`.
- **Definition:** the share of open-play ball losses the team won back within 5 s.
- **Formula (event-based):**
  - **Loss:** an incomplete pass (not out of play), a miscontrol, being dispossessed, or a failed dribble.
  - **Regained:** the team's next ball win (successful recovery, won interception or won tackle) or on-ball action (pass, carry, shot, dribble, completed receipt) comes in the same period within 5 s.
  - **Value:** the rate in %. `details` holds the counts of losses and regains.
- **Why event-based:** StatsBomb only starts a new possession once the other team establishes control, so quick win-backs stay inside one possession. A possession-based version found 1 in 33–45 (FINDINGS D11).
- **Edge cases:** the time filter applies to the loss; the regain may fall just after the window.
- **Validation:** fixture (N 1/2 = 50%, S 0/1); regression: the final 32.1% / 24.4%. That's in line with typical published counter-press rates.

## high_turnovers
- **Function:** `faa.metrics.pressing.high_turnovers`.
- **Definition:** ball-winning actions within 40 units of the opponent's goal (x ≥ 80).
- **Formula:** counts successful recoveries, won interceptions and won tackles. `details.ending_in_shot` counts those followed by a shot from the same team in the same possession.
- **Validation:** fixture; regression: the final 17 / 13.

## pass_network
- **Function:** `faa.metrics.passing.pass_network` (a team is required).
- **Definition:** completed passes between teammates, with average positions.
- **Formula:**
  - **Window:** by default, from kick-off to the team's first substitution or sending-off (`first_change_minute`). A minute filter overrides it.
  - **Nodes:** mean location of a player's passes and completed receipts; passes made and received; weighted degree (in + out); betweenness centrality on a directed graph with distance = 1 ÷ pass count (networkx).
  - **Edges:** `passer → recipient` counts. `values` = weighted degree per player.
- **Validation:** fixture chain A → B → C (betweenness of B = 0.5); regression: the final's Argentina network is 317 passes over minutes 0–63.

## xt_added
- **Function:** `faa.metrics.xt.xt_added(..., by="team" | "player", move_type, progressive_only)` and `value_moves`.
- **Definition:** expected threat added by successful open-play passes and carries: xT(end) − xT(start).
- **Formula:**
  - **Grid:** the xT grid (below) is passed in.
  - **Not valued:** failed moves, and set-piece passes (corners, free kicks, throw-ins, goal kicks, kick-offs).
  - **Progressive:** a move that ends at least 25% closer to the centre of the goal than it started.
  - **Top moves:** `details.top_moves` lists the most valuable moves with their event IDs.
- **Validation:** fixture with the hand-solved 2 × 1 grid (+0.25 / −0.25); regression: the final, Argentina 1.3555 / France 0.6919.

## set_pieces
- **Function:** `faa.metrics.set_pieces.set_pieces(..., kind="corner" | "free_kick")`.
- **Corners** (`pass_type = Corner`):
  - **Delivery:** `short` (shorter than 20 units and not into the box), otherwise StatsBomb's technique (`inswinging`, `outswinging`, `straight`, else `other`).
  - **Target zone:** box thirds relative to the corner's side (`near_post`, `central`, `far_post`), `edge_of_box` (96 ≤ x < 102), or `outside`.
- **Free kicks** (in the opponent's half, x ≥ 60): `direct_shot`, `into_box` or `other`.
- **Outcome:** shots by the same team later in the same possession, with their xG and goals. A direct free kick is its own shot.
- **Breakdowns:** `values` = count per routine; `details.by_routine` and `details.deliveries` hold the rest.
- **Validation:** fixtures; regression. Corner counts match SQL (11, 11, 8).

## box_entries / box_entries_per_possession
- **Functions:** `faa.metrics.attacking.box_entries` and `box_entries_per_possession`.
- **Definition:** a box entry is a completed pass, or a carry, that starts outside the opponent's penalty area and ends inside it (x ≥ 102, 18 ≤ y ≤ 62 in the attacking frame). Passes that start in the box, incomplete passes and shootouts don't count.
- **Per possession:** entries / the team's possessions in the window (StatsBomb possessions, counted by `possession_team`), 2 dp; `None` when the team had no possession. `box_entries` keeps it in `details.per_possession`, with `details.by_type` (passes vs carries) and `details.possessions`; `box_entries_per_possession` makes it the value.
- **Filters:** match, team, player, period and minutes apply; a zone filter does not (the box is the definition).
- **Across matches:** total entries is summed; per possession is **pooled** (Σ entries / Σ possessions), not a mean of match rates.
- **Validation:** hand-computed fixture in `tests/metrics/test_attacking.py` (3 entries / 4 possessions = 0.75; 1 / 2 = 0.5; pooled 4 / 5 = 0.8 where a mean of rates would give 0.875).
- **Real data:** the final, Argentina 19 entries (8 passes, 11 carries) in 114 possessions = 0.17, France 12 in 133 = 0.09. Across WC 2022 Germany got into the box most often per possession (0.30 over 3 matches), then Brazil (0.25) and England (0.22).

## offsides
- **Function:** `faa.metrics.attacking.offsides`.
- **Definition:** times a team was caught offside. StatsBomb records offside two ways, and both count: a pass with outcome `Pass Offside` (the passer's team) and a standalone `Offside` event (the offside player's team). `details.by_type` splits them.
- **The defending side:** `details.caught_opponent_offside` is the opponent's count, i.e. how often a team caught its opponent offside (a high line or an offside trap).
- **Not in the data:** goals disallowed for offside. StatsBomb doesn't record a ruled-out goal as a goal, and has no VAR flag; no team's goals in the data exceed its official score.
- **Across matches:** summed.
- **Validation:** fixture in `tests/metrics/test_attacking.py` (2 offside passes + 1 offside event = 3; normal and incomplete passes and shootout rows don't count).
- **Real data:** 250 offsides in WC 2022 (224 offside passes, 26 offside events).

## Player rankings (`by="player"`)
- **Function:** `faa.metrics.players.by_player(result, events)`: a team metric's counted events (its `event_ids`), grouped by the player on each event. Counts, or the sum of xG for `xg` (the result's `source`).
- **Metrics:** shots, shots_on_target, goals, xg, passes, pressures, high_turnovers, box_entries. (`xt_added` has its own `by` option.) Refused: rates (PPDA, pass completion, …) and offsides, where the event's player is not the one the number is about.
- **Own goals** count for the team but credit no player. Shootouts never count, as in the team metrics.
- **Across matches:** summed; `per_match` = total / matches the player **played** (from the lineups), so a striker with no shot in one match isn't flattered.
- **Validation:** hand-computed fixture in `tests/metrics/test_players.py` (shots 2 / 1 / 1; one goal credited and the own goal not; xG 0.6 / 0.1 / 0.05; 2 shots over 2 matches played = 1.0 per match).
- **Real data:** WC 2022 goals: Mbappé 8, Messi 7, Julián Álvarez 4, Giroud 4 (shootouts excluded). xG: Messi 6.74 over 7 matches (penalties included), Mbappé 4.58, Giroud 3.18.

## Combining results (`faa.metrics.aggregate`)
- **Functions:** `differences(a, b)`, `tournament_table(metric, results)`, `leader(metric, values)`. Pure, over `MetricResult`s; the tools `compare_metric` and `tournament_metric` call them.
- **`differences`:** for each key with a number on both sides, `b_minus_a` (rounded to 4 dp) and `pct_change` = 100 · (b − a) / a (1 dp; `None` when a = 0). If the sides share no key but each has exactly one (Argentina vs France), those two are compared.
- **`tournament_table`:** one row per team (or player) over many per-match results.
  - **Summed** (shots, shots on target, goals, xG, passes, pressures, high turnovers, xT, box entries, offsides): `value` = total, `per_match` = total / matches the key appears in, or the player's matches played when `appearances` is given.
  - **Pooled ratios:** PPDA = Σ opponent passes / Σ defensive actions; pass completion = Σ completed / Σ attempted (from `passes` results); counter-press regains = Σ regains / Σ losses; box entries per possession = Σ entries / Σ possessions (from `box_entries` results). A mean of match ratios would weight a 10-pass match like a 500-pass one.
  - **Averaged:** possession share = mean of match shares (each match counts once).
  - **Ranking:** rank 1 = highest, except PPDA (lowest = most intense press). Ties keep alphabetical order and consecutive ranks.
- **`leader`:** the highest and lowest key when there are ≥ 2 distinct numbers; for PPDA also `most_intense_press` (the lowest). It exists because models read PPDA backwards (FINDINGS A6).
- **Validation:** hand-computed fixtures in `tests/metrics/test_aggregate.py`, including a case where pooling (30 / 11 = 2.73) differs from the mean of match PPDAs (6.0).
- **Real data:** across WC 2022, Mexico pressed most intensely (pooled PPDA 9.58 over 3 matches), then Spain (10.35) and England (11.54). Mbappé added the most xT (1.5693 over 7 matches), just ahead of Messi (1.5678): equal at 2 decimals.

## Derived tables (`faa metrics build`)
- **`possessions`:** `build_possessions`, one row per possession. Columns: team, period, start minute and seconds, end seconds, play pattern, start location and type (first event by the team in possession), shots, goals and xG.
- **`passes_enriched`:** `faa.metrics.derived.passes_enriched`, every pass. Columns: recipient, type, height, length, cross, start and end, completion, completed final-third and box entries, progressive flag, and xT added (completed open-play passes only).

---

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

## xT grid
- **Function:** `faa.models.xt.fit.fit_xt` → `XTGrid`, stored in `artifacts/xt/grid.json` (built by `faa xt build-data` and then `faa xt fit`).
- **Definition:** for each of 16 × 12 cells, the probability that the possession ends in a goal (Karun Singh's Expected Threat).
- **Formula:** `xT(z) = s(z)·g(z) + m(z)·Σ T(z→z')·xT(z')`, solved by value iteration (81 iterations to 1e-7).
  - **s, m:** the shares of a cell's actions that are shots and moves.
  - **g:** the goal rate of shots from the cell.
  - **T:** successful-move transitions; failed moves lose the ball.
- **Data:** open-play passes and carries (416,397 moves) and open-play shots (5,802; 504 goals) from 250 matches: WC 2018, Euro 2020, Euro 2024, Copa América 2024 and AFCON 2023. WC 2022 is held out.
- **Result:** maximum 0.254 (central six-yard area); about 0.002 in a team's own half. Heatmap: [models/xt/xt_grid.png](models/xt/xt_grid.png); summary: [models/xt/summary.json](models/xt/summary.json).
- **Validation:**
  - **Hand-solved:** a 2 × 1 grid with a known answer (0.25 / 0.5).
  - **Open play only:** fitting and valuation exclude set pieces. Including them made a corner kick the final's top "threat" move (FINDINGS X11).

## Charts (`faa.viz.charts`)
Each chart returns a `ChartResult`: the PNG, **the exact data drawn**, event IDs and filters. It's built on the metric functions above, so a chart can't disagree with the numbers.

| Chart | Built on |
|---|---|
| `shot_map` | shots + `xg`; second team mirrored; goals filled, misses hollow, size = xG |
| `xg_timeline` | `xg_timeline`; step lines, goals labelled with the match-clock minute |
| `pass_network_chart` | `pass_network`; links with ≥ 3 passes in either direction |
| `pressure_heatmap` | pressures binned 6 × 4, counts labelled |
| `xt_pass_map` | `xt_added`; top N moves as numbered arrows with a ranked list |
| `set_piece_map` | `set_pieces`; deliveries coloured by routine (at most 3 colours, the rest "Other") |

- **Palette:** the dataviz reference palette, checked with its validator.
  - **Teams:** blue/orange pass CVD and normal-vision separation.
  - **Routines:** blue/orange/aqua pass all-pairs.
  - **Contrast:** orange and aqua are below 3:1 contrast, so every chart has direct labels or a legend, plus its data.
- **Names:** lineup nicknames ("Lionel Messi"), not StatsBomb's full names.
- **Attribution:** "Data: StatsBomb" and the logo on every chart.
