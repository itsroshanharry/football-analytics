# Analyst tools (MCP server)

Seven read-only tools over the WC 2022 analyst database, served over MCP (stdio). The agent (Phase 4) uses the same registry in-process (`faa.tools.registry.call_tool`), so the MCP server and the agent can never drift apart.

Data: StatsBomb.

## Run it

```bash
uv run faa tools serve                      # MCP server over stdio
uv run faa tools list                       # tool names and descriptions
uv run faa tools call compute_metric '{"name": "xg", "match_id": 3869685, "period": 2}'
```

**MCP Inspector** (browser UI for trying the tools):

```bash
npx @modelcontextprotocol/inspector uv --directory <path-to-repo> run faa tools serve
```

**Claude Desktop:** add to `claude_desktop_config.json`, using the absolute path to the repo:

```json
{
  "mcpServers": {
    "football-analyst": {
      "command": "uv",
      "args": ["--directory", "D:/roshan/football-analytics", "run", "faa", "tools", "serve"],
      "env": { "PYTHONUTF8": "1" }
    }
  }
}
```

The server needs the local data: run `uv run faa ingest`, `uv run faa xg score`, `uv run faa xt fit` and `uv run faa metrics build` once.

## The tools

| Tool | Input | Returns |
|---|---|---|
| `list_matches` | `team`, `stage`, `date_from`, `date_to` (all optional) | Match IDs, date, stage, teams, score (shootouts excluded) |
| `get_match_summary` | `match_id` | Score, stadium, referee, lineups (common names, starters and substitutes used), headline stats per team (shots, on target, goals, our xG, StatsBomb xG, possession, pass completion) |
| `list_metrics` | none | The 15 metrics `compute_metric` knows, with their options |
| `compute_metric` | `name`, `match_id`, optional `team`, `player`, `period`, `minute_from`, `minute_to`, `zone`, and metric options (`source`, `by`, `move_type`, `progressive_only`, `top_n`, `kind`); `by: "player"` credits shots, goals, xG, passes, pressures, high turnovers or box entries to players | `values` (per team or player), `unit`, `details`, the event IDs used, and `leader` (`highest`, `lowest`; for PPDA also `most_intense_press`, the lowest) |
| `compare_metric` | `name`, metric options, and two sides `a` and `b`, each a window (`match_id`, `team`, `player`, `period`, minutes, `zone`, optional `label`) | Both sides' values and `differences`: per key `a`, `b`, `b_minus_a`, `pct_change` (relative to `a`), **computed in code**. Two single-team sides (Argentina vs France) are compared directly. |
| `tournament_metric` | `name` (15 single-number metrics), optional `team`, `player`, `stage`, `period`, minutes, `zone`, `by` (`"player"`: rank players for xT and the metrics above), `limit` | A ranking across the matches that fit: `value`, `matches`, `per_match` (summed metrics) and `rank`, plus `ranked_by`; player rows carry their `team`, and `matches` is the matches they played. PPDA, pass completion, counter-press regains and box entries per possession are **pooled from counts**, not averaged; possession is the mean of match shares. `match_ids` in provenance. |
| `query_events` | A structured `QuerySpec`: `match_id`, `event_types`, `team`, `player`, `period`, minute range, `zone`, `outcome`, `completed`, `under_pressure`, `columns`, `order_by` (`time` / `xg_desc`), `limit` (≤ 200), `offset` | Matching rows (with IDs), `total_matching`, `next_offset` for paging |
| `make_chart` | `chart` (`shot_map`, `xg_timeline`, `pass_network`, `pressure_heatmap`, `xt_pass_map`, `set_piece_map`) plus the window filters | `image_ref` (PNG under `data/charts/`), title, **the exact data drawn**; over MCP the PNG also comes back as image content |
| `get_events` | `event_ids` (≤ 50) **or** `handle` + `offset` | Full StatsBomb events (evidence for a claim); `missing` IDs; `next_offset` when paging a handle |

Metric definitions: [METRICS.md](METRICS.md).

## Guarantees

- **No free-form SQL** (CLAUDE.md rule 3). `query_events` takes a validated spec that compiles to parameterised SQL (`faa.tools.query`):
  - every identifier (column, zone, ordering) comes from a whitelist;
  - every value is a bound parameter;
  - an unknown field such as `sql` is rejected.
- **Read-only.** The database connection is opened read-only, and tools are annotated `readOnlyHint`.
- **Provenance on every response** (rule 2): `{"result": ..., "provenance": {"tool", "params", "event_ids", "n_event_ids", "event_ids_handle"?, "row_count"?, "filters"?, "source"}}`.
- **Size caps:**
  - up to 100 event IDs inline; the full list sits behind a handle, which `get_events` pages through 50 at a time;
  - `query_events` returns up to 200 rows per call;
  - any list inside a result is capped at 100 items, with a `truncated` note.
- **Names:** teams match case-insensitively. A player can be given by StatsBomb's full name, by their common name ("Lionel Messi") or by a unique surname ("Messi").
  - **Ambiguous** names raise an error that lists the options ("Martínez": Emiliano, Lautaro or Lisandro).
  - **Unknown** names suggest the closest match ("Messy": "Lionel Messi").
  - **Output** always uses common names.
- **Actionable errors:** a bad call returns MCP `isError` with a message that says what was wrong and what is valid, such as a misspelt team, an option that doesn't apply to the metric, a missing team for a pass network, or an unknown match ID.
- **Minutes** are elapsed minutes, and `minute_to` is exclusive (0–30 = the first 30 minutes).
- **Arithmetic lives in tools, never in the LLM** (rule 1). Differences come from `compare_metric`, cross-match totals and rankings from `tournament_metric`, both built on the tested pure functions in `faa.metrics.aggregate`.
- **Memoised metric results:** each (metric, filter, options) result is cached in the tool context (2,048 entries), so a repeated tournament call is instant. A full 64-match ranking takes about 5 s cold, including process start.

## Tests

- **`tests/tools/test_query.py`:** SQL compilation, injection attempts, validation.
- **`tests/tools/test_tools.py`:** every tool on an invented database built through the real ingest pipeline, covering provenance, handles and paging, name resolution and error messages.
- **`tests/tools/test_mcp_server.py`:** the server through a real in-process `mcp.Client`: tool listing and schemas, structured results, `isError`, image content.
- **`tests/tools/test_stdio_real.py`:** the server as a **stdio subprocess** (as Claude Desktop and MCP Inspector run it), on the real WC 2022 database. Skips without local data.
