# CLAUDE.md — Football Analyst Agent

An AI analyst assistant for a football club's analysis department: it ingests StatsBomb open event data, computes metrics with tested code and self-trained models (xG, xT, pressing, pass networks, set pieces), auto-generates post-match reports, and answers follow-up questions through an LLM agent with charts and cited evidence. It is a portfolio project framed as a Forward Deployed Engineer engagement.

**Read `docs/PLAN.md` before starting any task.** It holds the full architecture, specs, phases and acceptance criteria.

## Non-negotiable rules
1. **The LLM never does arithmetic and never states a number not returned by a tool.** All numbers come from deterministic, tested code in `src/faa/metrics` or from trained models. A verifier node checks this.
2. **Every answer and tool output carries provenance** (tool name, params, StatsBomb event IDs).
3. **No free-form SQL from the LLM.** `query_events` takes a validated structured spec, compiles to parameterised read-only DuckDB SQL.
4. **Metrics are pure functions**: typed, no I/O, no LLM calls, unit-tested against hand-computed fixtures. Document each one in `docs/METRICS.md`.
5. **No logic in notebooks.** Notebooks import from `src/faa`.
6. **Never commit secrets or data.** Keys go in `.env` (see `.env.example`); `data/` is git-ignored.
7. **Log decisions** (and any change to acceptance targets) in `docs/DECISIONS.md`.
   Record what we learn (data quirks, model results, LLM behaviour, process lessons) with its evidence in `docs/FINDINGS.md`.
8. **Follow the StatsBomb open data licence:** state "Data: StatsBomb" and use the StatsBomb Media Pack logo on every chart, report, the UI and the README.
9. **Data scope:** the product (app DB, reports, agent, evals) covers **FIFA World Cup 2022 only**. Models (xG etc.) train on pooled shots from many competitions, and **WC 2022 is always the held-out test set**. Never train or tune on WC 2022 data.

## Environment constraints
- Owner's machine: Windows (WSL2 recommended), RTX 2050 **4 GB VRAM**, ~16 GB RAM that is usually heavily used. Keep memory low: DuckDB + Parquet, process per match, lazy reads.
- LLM via **API only**, never local. The wrapper in `src/faa/llm` is provider-agnostic: pick a model with `FAA_LLM_MODEL="<provider>:<model id>"` (prime, anthropic, openai, groq, custom; custom also covers Azure OpenAI's v1 API). The default provider is **Prime Intellect Inference**, paid from a small prepaid wallet. See `docs/LLM_PROVIDERS.md`.
- **Probe before use:** never use a new model for real work (agent, report, eval runs) until `uv run faa llm probe <spec> --budget-usd 0.05` has run on it and the result is logged in `docs/MODEL_PROBES.md`. Keep `max_tokens` capped, `temperature` explicit, and every run under a cost budget. Run batches through `faa.llm.metered.MeteredClient` (budget, JSONL log, concurrency cap). Check `uv run faa llm wallet` before and after large jobs. **Ask the owner before any run projected above $1**, projecting from that model's own probe usage, never another model's.
- Never read, print or commit `prime-inference-rules.md` or `.env`. They contain API keys.
- Windows: set `PYTHONUTF8=1` if a CLI crashes printing symbols.
- Classical ML runs on CPU locally. Heavy training (Transformer stretch) goes in portable scripts under `training/`, run on **Kaggle** (primary) or Colab, with checkpointing, fixed seeds and logged configs.
- Use `pathlib`; keep code cross-platform.

## Stack
Python 3.11+, `uv`, statsbombpy, DuckDB, Polars (pandas where libraries require it), scikit-learn, XGBoost/LightGBM, PyTorch (stretch), mplsoccer, MCP Python SDK, LangGraph, FastAPI, Next.js + TypeScript, pytest, ruff, mypy, GitHub Actions.

## Commands (create these as the project grows)
- `uv sync`: install
- `uv run pytest`: tests (`-m "not network"` skips tests that hit the internet, as CI does)
- `uv run mypy`: type check
- `uv run pre-commit install`: enable git hooks (once per clone)
- `uv run faa scope [--competition <id> --season <id>]`: check match count and 360 coverage
- `uv run faa xg build-data | train | score`: xG datasets, training and evaluation, `shots_enriched`
- `uv run faa xt build-data | fit`: xT move data and grid
- `uv run faa metrics build`: rebuild `possessions` and `passes_enriched`
- `uv run faa viz render [--match <id>]`: regenerate the README chart gallery (PNGs only)
- `uv run faa ask "question" [--backend mcp|inprocess] [--budget-usd X]`: run the agent (see `docs/AGENT.md`)
- `uv run faa tools serve`: MCP server over stdio (`faa tools list`, `faa tools call <tool> '<json>'` to debug; see `docs/TOOLS.md`)
- `uv run faa llm models`: Prime-hosted models with tool calling and prices
- `uv run faa llm probe <spec>... [--budget-usd X] [--case NAME]`: cheap capability and cost probe
- `uv run faa llm wallet`: Prime wallet balance
- `uv run ruff check . && uv run ruff format .`: lint/format
- `uv run faa ingest --competition <id> --season <id>`: ingest data
- `uv run faa report --match <id>`: generate post-match report
- `uv run faa api serve`: API + UI on http://127.0.0.1:8000 (build the UI first: `cd frontend && npm install && npm run build`; see `docs/UI.md`)
- `deploy/deploy.sh [--data]`: deploy the committed code (and data) to the public server (see `docs/DEPLOY.md`)
- `uv run faa api warm-cache [--dry-run]`: pre-warm the answer cache (on the server: `docker compose exec app faa api warm-cache`)
- `uv run faa eval build | run [--subset N] [--dry-run] | score <results> | baseline <results>`: eval banks, runs and scoring (see `evals/README.md`)

## Working style
- Work phase by phase as in `docs/PLAN.md` §8. Confirm the phase's "Done when" criteria before moving on.
- Write tests first for metrics and tools.
- Keep PRs and commits small and focused.
- If a spec in PLAN.md is ambiguous or seems wrong, ask rather than guess, then record the resolution in `docs/DECISIONS.md`.
