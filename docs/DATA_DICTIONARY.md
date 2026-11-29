# Data dictionary

Tables in `data/analyst.duckdb` (FIFA World Cup 2022). They are built by `uv run faa ingest` from StatsBomb open data. Every table is also stored as Parquet under `data/parquet/<table>/<partition>.parquet`. Everything under `data/` is git-ignored (StatsBomb licence).

Data: StatsBomb.

## Pipeline

`fetch → cache raw JSON (data/raw/*.json.gz) → validate (pydantic, src/faa/ingest/schema.py) → flatten (src/faa/ingest/flatten.py) → Parquet → DuckDB`

- **Idempotent:** each write replaces one partition (one match, or one competition-season) in a single transaction. Re-running never duplicates rows.
- **Validated:** every field we read is checked for presence and type. Unknown new fields are kept, and structural changes fail loudly.
- **Cross-check (2026-11-28):** goals counted from events (`Shot` with outcome `Goal`, plus `Own Goal For`, periods 1–4) equal the official score in all 64 matches. That is 172 goals, the tournament total.
- **Sizes for WC 2022:** 64 matches, 234,637 events, 1,494 shots (41 of them in shootouts), 3,244 lineup rows and 3,084,800 player positions in 360 frames. Fresh ingest takes about 76 s; re-ingest from cache about 51 s. On disk: raw 77 MB, Parquet 66 MB, DuckDB 114 MB.

## Coordinate system (verified on WC 2022 data)

- **Pitch:** StatsBomb's pitch is **120 × 80** (units are roughly yards). The origin is the top-left corner: `x` runs along the length (0–120) and `y` across the width (0–80). The goal being attacked is at `x = 120`, with posts at `y = 36` and `y = 44` and its centre at `(120, 40)`.
- **Locations are in the acting team's frame.** Every event location is given as if the team *performing the event* attacks left → right, towards `x = 120`. This holds in every period (shots have `x ≥ 89` in periods 1–4), so there is no half-time flip to undo. Defensive events are in the defender's own frame: goalkeeper actions sit at `x ≈ 1–11`, and clearances have median `x ≈ 13`.
- **360 frames and shot freeze-frames use the same frame as their event.** The 360 `actor` position equals the event location, and the opposing keeper sits near `(118, 40)` on shots.
- **Putting both teams on one pitch:** to show team B's events from team A's point of view, map `x' = 120 − x` and `y' = 80 − y`. Derived tables state which frame they use.
- **Shot freeze-frames** (`details.shot.freeze_frame`) exist for every non-penalty shot, in every competition checked (back to 1974). They give the positions of the players near the shot, including the keeper. They are separate from 360 data, which only some competitions have.

## Tables

### `competitions` (key: `competition_id`, `season_id`)
`competition_id`, `season_id`, `competition`, `season`, `country`, `gender` (`male`/`female`), `youth`, `international`, `has_360`.

### `matches` (key: `match_id`; written per competition-season)
`match_id`, `competition_id`, `competition`, `season_id`, `season`, `match_date`, `kick_off`, `stage` (e.g. `Group Stage`, `Final`), `match_week`, `home_team_id`, `home_team`, `away_team_id`, `away_team`, `home_score`, `away_score`, `stadium`, `referee`, `has_360`, `data_version`, `last_updated`.

Scores exclude penalty shootouts; the final is recorded as 3–3.

### `events` (key: `id`; written per `match_id`)

One row per StatsBomb event. `id` is StatsBomb's event UUID and is the provenance key cited in answers.

| Column | Meaning |
|---|---|
| `match_id`, `id`, `index` | Match, event UUID, order within the match |
| `period` | 1–2 normal time, 3–4 extra time, **5 = penalty shootout** (exclude from xG and match stats) |
| `timestamp`, `period_seconds`, `minute`, `second` | Time in the period (`minute` continues across periods, e.g. 45+) |
| `type` | Event type, e.g. `Pass`, `Shot`, `Pressure`, `Ball Receipt*`, `Carry` (33 types in WC 2022) |
| `possession`, `possession_team_id`, `possession_team` | Possession sequence number and the team in possession |
| `play_pattern` | e.g. `Regular Play`, `From Corner`, `From Counter` |
| `team_id`, `team`, `player_id`, `player`, `position` | Who performed the event |
| `location_x`, `location_y` | Event location (acting team's frame) |
| `end_x`, `end_y`, `end_z` | End location from the type's attributes (pass, carry, shot, goalkeeper). `end_z` is the shot height |
| `duration` | Seconds |
| `outcome`, `body_part` | From the type's attributes. A NULL pass `outcome` means the pass was completed |
| `under_pressure`, `counterpress`, `off_camera`, `out` | Flags |
| `related_events` | UUIDs of linked events (e.g. pass → ball receipt) |
| `details` | JSON of every type-specific attribute (e.g. `{"pass": {...}}`, `{"shot": {...}}`), kept losslessly. Query it with DuckDB JSON functions |

### `lineups` (key: `match_id`, `player_id`)
`match_id`, `team_id`, `team`, `player_id`, `player`, `nickname`, `jersey_number`, `country`, `started` (in the starting XI), `played` (appeared at all), `positions` (JSON: position spells with from/to times), `cards` (JSON).

### `freeze_frames` (written per `match_id`)
One row per player visible in a 360 frame: `match_id`, `event_id` (the event the frame belongs to), `teammate` (relative to the actor), `actor`, `keeper`, `x`, `y`.

### `frame_visible_areas` (written per `match_id`)
`match_id`, `event_id`, `visible_area` (the camera's visible polygon as a flat `[x1, y1, x2, y2, …]` list).

### Views
- `teams`: `team_id`, `team`, from `matches`.
- `players`: `player_id`, `player`, `nickname`, `country`, `matches_played`, from `lineups`.

### `shots_enriched` (derived; rebuilt by `uv run faa xg score`)
One row per WC 2022 shot, excluding shootouts: 1,453 rows.
- **Keys and context:** `shot_id` (the event UUID; joins to `events.id`), `match_id`, `competition_id`, `season_id`, `period`, `minute`, `team_id`, `player_id`, `has_360`.
- **Outcome and xG:** `is_goal`, `statsbomb_xg` (StatsBomb's model), `xg` (our model; docs/models/xg/MODEL_CARD.md).
- **Features:** every feature in `faa.models.xg.features`. These include `distance`, `angle`, `body_part`, `shot_type`, `technique`, `play_pattern`, `assist_type`, `assist_length`, the situation flags and the `ff_*` freeze-frame features.
- **Frame:** coordinates are in the shooting team's frame (attacking x=120).

### `possessions` (derived; rebuilt by `uv run faa metrics build`)
One row per (`match_id`, `possession`): 11,080 rows.
- **Who and when:** `team`, `team_id`, `period`, `start_minute`, `start_seconds`, `end_seconds`, `play_pattern`, `n_events`, `first_event_id`.
- **Start:** `start_x`, `start_y`, `start_type` and `start_event_id`, from the first event by the team in possession, in its frame.
- **Outcome:** `shots`, `goals`, `xg` (our model).
- **Caution:** quick win-backs stay inside one StatsBomb possession (FINDINGS D11), so don't count turnovers from this table.

### `passes_enriched` (derived; rebuilt by `uv run faa metrics build`)
One row per pass (shootouts excluded): 68,515 rows.
- **The pass:** `id`, `match_id`, `period`, `minute`, `second`, `possession`, `team`, `player`, `pass_recipient`, `pass_type` (null = open play), `pass_height`, `pass_length`, `pass_cross`, `location_x`, `location_y`, `end_x`, `end_y`, `outcome`, `under_pressure`.
- **Derived flags:** `completed`; `into_final_third` and `into_box` (completed passes only); `progressive` (ends ≥ 25% closer to goal).
- **Threat:** `xt_added` (completed open-play passes only, else null).

### Events-frame extras (from `AnalystDB.events`, not stored)
- `xg`: our model's xG, on shots.
- `player_nickname`: the common name, from `lineups.nickname`.

## xG datasets (`data/xg/`, not in DuckDB)
- `train_shots/<competition_id>_<season_id>.parquet`: shot contexts for 79 competition-seasons (every open-data competition except WC 2022). That is 99,411 shots from 3,897 matches, 65,125 of them men's. Each row holds the raw shot, key pass, previous events and 360 frame as JSON.
- `test_shots.parquet`: the same for WC 2022, the held-out test set.
- `train_features.parquet`, `test_features.parquet`: cached features for those shots.
- **Known upstream issue:** StatsBomb's `three-sixty/3845506.json` (Women's Euro 2022) is corrupt, with NUL bytes partway through. That match's shots are kept but marked non-360.
