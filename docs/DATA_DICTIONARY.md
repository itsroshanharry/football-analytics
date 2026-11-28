# Data dictionary

Tables, columns and the coordinate system for `analyst.duckdb` (WC 2022) and the training shot store. **Filled in during Phase 1** as the ingestion connector lands.

## Coordinate system (to be confirmed against real events in Phase 1)
- StatsBomb pitch: **120 × 80** units, origin at the top-left. `x` runs along the pitch length (0–120) and `y` across its width (0–80).
- In raw StatsBomb event data, each event's location is given from the perspective of the team performing it, attacking left → right. Phase 1 must verify this per period, document any exceptions, and confirm that derived tables normalise every team to attack left → right.

## Tables
| Table | Store | Grain | Primary key | Status |
|---|---|---|---|---|
| `competitions` | analyst | competition-season | (`competition_id`, `season_id`) | Phase 1 |
| `matches` | analyst | match | `match_id` | Phase 1 |
| `teams` | analyst | team | `team_id` | Phase 1 |
| `players` | analyst | player | `player_id` | Phase 1 |
| `lineups` | analyst | player × match | (`match_id`, `player_id`) | Phase 1 |
| `events` | analyst | event | `id` (StatsBomb event UUID, used for provenance) | Phase 1 |
| `freeze_frames` | analyst | player × 360 frame | (`event_uuid`, row) | Phase 1 |
| `possessions` | analyst (derived) | possession | (`match_id`, `possession`) | Phase 1 |
| `shots_enriched` | analyst + training (derived) | shot | `id` | Phase 1 |
| `passes_enriched` | analyst (derived) | pass | `id` | Phase 1 |
