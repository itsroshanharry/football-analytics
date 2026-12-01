# Post-match report

`uv run faa report --match <id> [--no-narrative] [--model <spec>] [--budget-usd 0.05] [--out <file>]`

Data: StatsBomb.

One self-contained HTML file per match (charts and the StatsBomb logo inlined), written to `data/reports/<match_id>.html` (git-ignored, like all derived data). The summary is also stored as `<match_id>.narrative.json`, so when the layout changes (`RENDER_VERSION` in `faa.report.render`) the API rebuilds the page from the data and the stored summary at no LLM cost (ADR-031).

## Sections

| Section | Built from |
|---|---|
| Header | match metadata, both teams' flags, score (shootouts excluded) |
| Summary | an LLM writes 4–6 sentences from the report's own numbers; the agent's verifier checks every number (support, attribution, PPDA direction). Two retries with feedback, else the report ships **without** a summary and says so. |
| Headline | `get_match_summary`: goals, shots, on target, our xG and StatsBomb xG, possession, pass completion; the goal list with match-clock minutes and penalty/own-goal flags |
| Chances | `make_chart` xG race and shot map |
| Pass networks | `make_chart` pass network per team, until the first substitution |
| Pressing | `compute_metric` PPDA, pressures, counter-press regains, high turnovers (and those ending in a shot); a pressure heatmap per team |
| Set pieces | `compute_metric set_pieces` totals per team for corners and attacking free kicks: taken, led to a shot, shots, xG, goals |
| Top performers | `compute_metric xt_added by=player`, top 5 per team |

Every section lists its tool calls and the number of StatsBomb events behind them (an "Evidence" fold-out), so each number traces to the data.

## Performance (target < 2 minutes)

The final (Argentina v France): sections in 3.2 s, 16.4 s in total with the summary (one LLM call on gpt-6-luna, $0.0004, verified on the first attempt). File size 760 KB.

## Not yet automatic after ingestion

PLAN.md §6.6 asks for a report "automatically after ingestion". A new match first needs xG scoring and derived tables, and `faa xg score` currently scores the whole WC 2022 feature set at once. With a fixed dataset, reports run on demand; a per-match pipeline (ingest → xG score → metrics build → report) is deferred (ADR-028).

## Tests

`tests/report/test_report.py`: every section on the invented database, provenance on every section, the HTML is static and carries the attribution, and the summary is either verified or withheld (an invented number is rejected on every retry).
