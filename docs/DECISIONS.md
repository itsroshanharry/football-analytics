# Decision log

ADR-style record of decisions and of any change to acceptance targets (PLAN.md §1.4). Newest entries at the bottom. Status is one of: **Accepted**, **Proposed** (waiting on the owner), **Superseded**.

---

## ADR-001: Product scope is FIFA World Cup 2022
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted
- **Decision:** The app database, auto-report, chat agent and eval bank cover FIFA World Cup 2022 only (PLAN.md §3.4).
- **Verified against StatsBomb open data on 2026-11-28** (`competitions.json` and `matches/43/106.json`; reproducible with `uv run faa scope`):
  - `competition_id = 43`, `season_id = 106`, men's, international.
  - **64 matches**, 2022-11-20 to 2022-12-18.
  - Stages: Group Stage 48, Round of 16 8, Quarter-finals 4, Semi-finals 2, 3rd Place Final 1, Final 1.
  - **360 data available for all 64 matches** (`match_status_360 = "available"`).
  - StatsBomb last updated this season's data on 2026-05-04. Re-run `faa scope` before a full ingest to confirm nothing changed.
- **Alternatives:** Euro 2024 (also complete with 360). It remains a valid swap.
- **Consequence:** The constants `WC2022_COMPETITION_ID`, `WC2022_SEASON_ID` and `WC2022_EXPECTED_MATCHES` live in `src/faa/config.py`.

## ADR-002: Model training scope is separate from product scope
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted
- **Decision:** xG (and later xT/sequence models) train on shots pooled from many open-data competitions. **All WC 2022 matches are the held-out test set** and are never used for training or tuning. Validation is a by-match split of the training pool. Distribution-shift ablations (gender, pre-2010 seasons, 360 vs non-360) are required (PLAN.md §6.2).
- **Why:** Broader training data gives better models. A narrow product scope keeps the analytics, evals and demo deep and reliable.

## ADR-003: StatsBomb licence conditions
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted
- **Source:** `LICENSE.pdf` in the open-data repo, read in full on 2026-11-28 ("StatsBomb Public Data User Agreement", last updated 8 September 2023). The repo now redirects from `statsbomb/open-data` to `hudl/open-data`. `statsbombpy` still works through the redirect.
- **Conditions and how this project meets them:**
  | Clause | Condition | How we comply |
  |---|---|---|
  | README T&Cs, §1.4 | State the data source as StatsBomb and accredit any published analysis with the StatsBomb logo. | `faa.attribution` adds "Data: StatsBomb" + logo to every matplotlib chart (`add_attribution`) and gives an HTML footer for reports/UI (`html_attribution`). The README carries both. The logo (`src/faa/assets/statsbomb_logo.png`) is the "SB - Icon Lockup - Colour positive" file from the repo's `img/` folder, resized to 1200 px wide. |
  | §1.2.1 | Do not distribute, reproduce or provide the data to third parties. | `data/`, `*.duckdb` and `*.parquet` are git-ignored and blocked by a pre-commit hook. **Open issue for Phase 8:** a public demo must not offer the raw data for download, and the evidence view should show only the event fields needed to back a claim. Revisit before deploying. |
  | §1.2.2 | No commercial use of the data or of analysis derived from it. | Non-commercial portfolio project; stated in the README. |
  | §1.2.4 | Nothing defamatory or damaging to any person or organisation. | Agent prompts must stay factual. False-premise and evaluative answers cite evidence. |
  | §2.2 / preamble | StatsBomb asks users to register at statsbomb.com/resource-centre. | **Owner action**, not yet done. |
  | Preamble | Analysis is not necessarily StatsBomb's opinion. | Disclaimer in the README. |
  | §7 | Data stays StatsBomb's property; no modifying or redistributing without consent. | Derived tables stay local; only code, metrics definitions and aggregate results are published. |
- **Note:** The Media Pack page linked from the README (statsbomb.com/media-pack) was not checked. The logo was taken from the open-data repo itself. Swap it if the Media Pack has a preferred variant.

## ADR-004: Tooling and repo layout
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted
- **Decisions:**
  - Python **3.12** pinned in `.python-version` (`requires-python >= 3.11`). Chosen for broad wheel support across XGBoost, PyTorch and LangGraph.
  - `uv` with a committed `uv.lock`. CI uses `uv sync --locked`.
  - Package `faa` under `src/` with a `faa` console script (Typer).
  - ruff (lint + format, line length 100), mypy run on the whole package, **strict** on `metrics`, `tools`, `agent`, `llm` and `attribution`.
  - pytest. Tests that need the internet are marked `network` and excluded in CI.
  - pre-commit: standard hygiene hooks, ruff via `uv run` (so it matches the lockfile), and a hook that refuses data files.
  - `PLAN.md` moved from the repo root to `docs/PLAN.md`, where `CLAUDE.md` and the target structure expect it. The repo folder is `football-analytics`, not `football-analyst-agent` as in PLAN.md §5. That is cosmetic and left as is.

## ADR-005: Provider-agnostic LLM wrapper
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted
- **Decision:** Agent code depends on the `faa.llm.LLMClient` protocol and neutral types (`Message`, `ToolSpec`, `ToolCall`, `ToolResult`, `LLMResponse`). The wrapper does one request/response turn. The agent (LangGraph, Phase 4) owns the tool loop.
- **Anthropic adapter details:**
  - Uses the official `anthropic` SDK (2.x) through `client.beta.messages.create`.
  - Sends server-side refusal fallbacks (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`). On models without fallbacks the request just runs on the requested model.
  - A `refusal` stop reason raises `LLMRefusalError`. The agent should turn that into an honest "can't answer".
  - Assistant turns keep Claude's raw content blocks and replay them unchanged, which keeps thinking blocks valid during tool loops.
  - Effort is passed through `output_config.effort`. Opus 5.5 defaults to `medium` when unset.
- Groq and Azure OpenAI adapters raise `NotImplementedError` until needed. A `ScriptedLLMClient` gives deterministic tests (e.g. the Phase 4 verifier test).

## ADR-006: Default LLM models (PLAN.md §10 Q3)
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Proposed (owner to confirm)
- **Proposal:** Agent model `claude-opus-5-5`. CI eval-subset model `claude-sonnet-5-5`. Both can be overridden with `FAA_LLM_MODEL` and `FAA_LLM_EVAL_MODEL`.
- **Why:** Opus 5.5 is the current default Claude model. A cheaper model keeps CI cost bounded (PLAN.md §7.4). Measure cost and accuracy on the first baseline (Phase 5) before settling. `claude-haiku-5-5` is cheaper still, but it has no server-side refusal fallback.

## ADR-007: Polars vs pandas (PLAN.md §10 Q4)
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Proposed (owner to confirm)
- **Proposal:** Polars is the default for our own transforms and the metrics layer, using DuckDB → Arrow → Polars with no copies. pandas is used only at library boundaries (statsbombpy returns, mplsoccer inputs), converted once at the edge.
- **Why:** Lower memory and lazy evaluation suit the 16 GB machine (PLAN.md §3.1).

## Open questions carried forward
- **PLAN.md §10 Q5 (deployment target):** deferred to Phase 8. Constrained by ADR-003 §1.2.1: the demo must not redistribute raw data.
