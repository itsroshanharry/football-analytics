# Football Analyst Agent — Project Plan

> Context document for Claude Code. Read this fully before starting any phase.
> `CLAUDE.md` in the repo root holds the standing rules; this file holds the full plan.

---

## 1. Purpose

### 1.1 What we are building
An AI analyst assistant for a football club's analysis department. It:
1. **Ingests** match event data (StatsBomb open data).
2. **Computes** standard and custom metrics with deterministic, tested code and self-trained models (xG, xT, pressing, pass networks, set pieces).
3. **Generates** an automated post-match report after each match is ingested.
4. **Answers** follow-up questions in a chat UI through an LLM agent that calls tools, returns charts, and cites the exact events behind every claim.
5. **Is evaluated** against a large ground-truth question bank, with a CI gate.

### 1.2 Why (portfolio goals)
The owner is an AI Engineer (Accenture: multi-agent LLM systems, RAG/GraphRAG, MCP, A2A, eval pipelines, RL environments). This project is built to:
- **Reinforce Forward Deployed Engineer (FDE) skills.** Treat a club's analysis department as the "customer": discovery → integration with their data → acceptance criteria → evals before trust → shipped, usable tool.
- **Fill resume gaps.** The resume is LLM/agent-heavy. This project adds **self-trained ML models** (scikit-learn/XGBoost, PyTorch), **structured/spatial data work**, and **data visualisation/design**.
- **Match sports-tech roles.** It aligns with roles like Arsenal's Research Engineer (Python, SQL, TypeScript, PyData stack, full-stack data apps, applied ML, automating analysis workflows, design sense, PyTorch nice-to-have).
- **Stay transferable.** Outside football it reads as "agentic analytics over structured data with verified outputs".

### 1.3 Customer brief (to be written up in the README)
Imagine the post-match workflow of a performance analyst:
- After every match they manually pull stats, rebuild the same charts, find key moments and write a report for coaches. This takes hours per match.
- Coaches then ask ad-hoc follow-ups ("Why did our press drop after 60'?") that each need more manual digging.
- **Pain points:** repetitive work, slow turnaround, and no easy way to check where a number came from.
- **Our solution:** automate the repeatable report, and give analysts a chat assistant for follow-ups that is fast, cites its evidence, and never invents numbers.

### 1.4 Acceptance criteria (the "contract" with the customer)
| Criterion | Target |
|---|---|
| Post-match report generation time | < 2 minutes per match |
| Numeric answer accuracy on eval bank | ≥ 95% |
| Hallucinated-number rate (numbers not traceable to a tool output) | 0% |
| Correct refusal on out-of-scope / unanswerable questions | ≥ 90% |
| False-premise questions corrected | ≥ 90% |
| Chat P95 latency (non-chart questions) | < 20 s in the eval (was 15 s; changed by ADR-034 once the baseline existed) |
| Every numeric claim links to evidence (event IDs / tool output) | 100% |

These are initial targets. Adjust them once baselines exist, and record the changes in `docs/DECISIONS.md`.

---

## 2. Core design principle

**The LLM never does arithmetic and never states a number it did not receive from a tool.**

- All numbers come from deterministic, unit-tested Python (metrics layer) or from trained models with documented evaluation.
- The LLM interprets the question, plans, chooses tools, and explains results.
- A **verifier** step checks every number in a draft answer against the tool outputs before the answer is returned.
- Every answer carries **provenance**: the tool calls made and the event IDs used.

---

## 3. Constraints & environment

### 3.1 Owner's hardware
- Windows laptop, **NVIDIA RTX 2050 (4 GB VRAM)** plus Intel UHD integrated GPU.
- **~16 GB RAM, often 80%+ used at idle.** Memory efficiency matters.
- NVMe SSDs.

### 3.2 Implications
- **WSL2 (Ubuntu) is recommended** for development; keep everything else cross-platform. Use `pathlib`, with no hard-coded `/` or `\\` paths.
- Prefer **DuckDB + Parquet + Polars** (or pandas with care) over loading everything into memory. Process match by match where possible.
- Classical ML (xG, xT, boosting) runs on **CPU locally**.
- The **LLM is accessed via API only** (no local LLMs; 4 GB VRAM is too small for reliable tool calling). The default provider is **Prime Intellect Inference** (OpenAI-compatible, prepaid credits). Every model is probed cheaply before use (`faa llm probe`; DECISIONS.md ADR-008/009).
- Heavy training (Phase 7 Transformer, any CV work) runs on **free cloud GPUs**:
  - **Kaggle Notebooks** (primary): ~30 GPU-h/week, P100 16 GB or 2×T4, 12 h sessions.
  - **Google Colab free** (backup): T4-class, not guaranteed, can disconnect.
  - **Lightning AI Studio** (optional): persistent workspace, limited free credits.
  - GitHub Codespaces has **no GPU** (the GPU machine type was retired in 2025). Use it for CPU-only coding at most.
- Training scripts must therefore be **portable**: runnable as a plain script, configurable by CLI or YAML, with checkpointing, fixed seeds and logged configs. Trained artefacts (`.pt`, `.joblib`) are downloaded and loaded locally for inference.

### 3.3 Data & licensing
- Source: **StatsBomb Open Data** via the `statsbombpy` package (event data; 360 freeze-frames for some competitions).
- Open data covers **selected competitions only**, not every match, and it is **event data, not video or tracking**.
- **Attribution (required):** StatsBomb asks that anyone publishing, sharing or distributing analysis based on the data **states the data source as StatsBomb** and **uses the StatsBomb logo from its Media Pack**. Apply this to every chart, the UI footer, generated reports and the README.
- **TODO (Phase 0):** read `LICENSE.pdf` in the `statsbomb/open-data` repo in full and note any further conditions in `DECISIONS.md`.

### 3.4 Data scope decisions (decided)
- **Product scope = FIFA World Cup 2022 only** (full tournament, 64 matches, 360 data available). The ingested app database, the auto-report, the chat agent and the eval bank all target WC 2022.
  - Rationale: a complete tournament (every team's every match, so no one-team bias), 360 data for richer xG/pressing features, well-known storylines (good for demos and false-premise evals), modern tactics, and a size that suits the owner's laptop.
  - Alternative considered: UEFA Euro 2024 (also full and also 360). Rejected only for global recognisability; it remains a valid swap.
  - Not available: World Cup 2026 is **not** in StatsBomb open data. The Messi La Liga seasons cover Barça matches only (one-team bias) and have 360 data only for 2020/21.
- **Model training scope ≠ product scope.** The xG model (and later xT/sequence models) trains on a **pooled set of shots from many open-data competitions**, with **all WC 2022 matches held out** as the test set. See §6.2.
- This separation is deliberate: training data breadth makes models better; product scope narrowness keeps the analytics, evals and demo deep and reliable.

---

## 4. Tech stack

| Area | Choice | Notes |
|---|---|---|
| Language | Python 3.11+ (backend/ML), TypeScript (frontend) | |
| Env/packaging | `uv` | `pyproject.toml`, lockfile committed |
| Data access | `statsbombpy` | Cache raw JSON locally |
| Storage/query | Parquet + **DuckDB** | Single local `.duckdb` file |
| DataFrames | **Polars** (preferred), pandas where libraries need it | |
| Classical ML | scikit-learn, XGBoost or LightGBM | |
| Deep learning | PyTorch | Phase 7 only |
| Viz | **mplsoccer**, matplotlib | Return PNG/SVG plus the underlying data |
| Tool server | **MCP** (official Python SDK / FastMCP) | Reuses the owner's MCP experience |
| Agent | **LangGraph** | Planner → executor → verifier → composer |
| LLM | Provider-agnostic wrapper, model chosen by `provider:model` spec. Default Prime Inference (open-weight models); also Anthropic, OpenAI, Groq, and any OpenAI-compatible server (Azure v1, vLLM, ...) | Keys via env vars only; probe before use; per-run cost budget |
| API | FastAPI + WebSockets (streaming) | |
| Frontend | Next.js + React + TypeScript | Streamlit allowed as an interim prototype |
| Tests | pytest (+ hypothesis optional) | |
| Lint/format/types | ruff, ruff format, mypy (gradual) | |
| CI | GitHub Actions | Tests + lint + eval gate |
| Containers | Docker (Phase 8) | |

---

## 5. Repository structure (target)

```
football-analyst-agent/
├── CLAUDE.md
├── README.md                    # customer brief, demo, results, attribution
├── pyproject.toml
├── .env.example                 # ANTHROPIC_API_KEY=, GROQ_API_KEY=, ...
├── docs/
│   ├── PLAN.md                  # this file
│   ├── DECISIONS.md             # ADR-style log of decisions & target changes
│   ├── DATA_DICTIONARY.md       # tables, columns, coordinate system
│   └── METRICS.md               # definition of every metric + validation notes
├── data/                        # git-ignored
│   ├── raw/                     # cached StatsBomb JSON
│   ├── parquet/
│   └── analyst.duckdb
├── src/faa/                     # "football analyst agent"
│   ├── config.py
│   ├── ingest/                  # connector: fetch, flatten, validate, load
│   ├── metrics/                 # pure functions: xg, xt, pressing, passing, set_pieces
│   ├── models/                  # training + inference for xG, xT, sequence model
│   ├── viz/                     # mplsoccer chart builders
│   ├── tools/                   # MCP server exposing tools
│   ├── agent/                   # LangGraph graph, nodes, prompts, verifier
│   ├── report/                  # automated post-match report
│   ├── api/                     # FastAPI app
│   └── llm/                     # provider-agnostic client wrapper
├── evals/
│   ├── generators/              # code that builds questions + ground truth from data
│   ├── banks/                   # generated question banks (versioned JSONL)
│   ├── runners/                 # run agent over bank, score, write results
│   └── results/                 # baseline + candidate results (JSON)
├── training/                    # portable scripts for Kaggle/Colab
├── notebooks/                   # exploration only; no logic lives here
├── frontend/                    # Next.js app
└── tests/                       # unit + integration tests mirroring src/
```

---

## 6. Component specifications

### 6.1 Data layer (`src/faa/ingest`)
- **Competition:** **FIFA World Cup 2022** for the product database (see §3.4). Look up its `competition_id`/`season_id` from `competitions.json` and confirm the match count (64) and 360 coverage during Phase 0.
- **Two ingestion targets:**
  1. `analyst.duckdb`: WC 2022 only, the full schema (events, lineups, 360 frames, derived tables). Powers the app.
  2. `training.duckdb` (or Parquet only): **shots only**, pooled across many competitions, for model training. Lighter schema: shot events + 360 frames where available + `competition_id`, `season_id`, `gender`, `match_date`, `has_360`.
- **Pipeline:** `fetch → cache raw JSON → flatten nested fields → validate schema → write Parquet → load into DuckDB`.
- **Idempotent:** re-running ingestion for a match replaces its rows rather than duplicating them.
- **Schema validation:** pydantic or pandera; fail loudly on unexpected structure.
- **Tables (initial):**
  - `competitions`, `matches`, `lineups`, `players`, `teams`
  - `events` (one row per event; keep the StatsBomb event `id` as the primary key for provenance)
  - `freeze_frames` (360 data, if available)
- **Derived tables:** `possessions`, `shots_enriched` (features for xG), `passes_enriched`.
- **Coordinates:** StatsBomb pitch is 120×80. Document the orientation (attacking direction per team/period) in `DATA_DICTIONARY.md`, and normalise so that each team attacks left→right in derived tables.
- **CLI:** `uv run faa ingest --competition <id> --season <id>` and `uv run faa ingest --match <id>`.

### 6.2 Metrics layer (`src/faa/metrics`)
Pure functions with typed inputs/outputs, no LLM calls, no global state. Each metric is documented in `METRICS.md` with its definition, formula, edge cases and a validation note.

Build order:
1. **xG model** (`models/xg`)
   - Features: distance, angle, body part, shot type (open play/free kick/penalty), technique, assist type (through ball, cross, cutback…), first-time, under pressure, defenders in the shot cone and GK position (from 360 data when available).
   - **Training data:** pooled shots from multiple open-data competitions (e.g. Euro 2020/2024, Bundesliga 2023/24, Ligue 1 2021/22 & 2022/23, MLS 2023, AFCON 2023, La Liga seasons, Premier League 2015/16, Copa América 2024). **Test set: all WC 2022 shots (never used in training or tuning).** Validation: a held-out split *by match* from the training pool.
   - **Distribution-shift checks (required):** (a) men's vs women's competitions: start with men's only for the main model, then test whether adding women's data helps or hurts on WC 2022; (b) older seasons (pre-2010): check whether including them changes test performance; (c) 360 vs non-360 shots: train a "with 360 features" model on 360-available shots and a "base" model on all shots, and report both. Record each ablation in `docs/METRICS.md`.
   - Possible features for context: `has_360`, `gender` (if pooled), competition type (league/tournament); evaluate whether they help.
   - Models: logistic regression baseline → gradient boosting.
   - Evaluation: log loss, Brier score, ROC-AUC, **calibration plot**, comparison against StatsBomb's provided xG, all on the WC 2022 test set. No leakage across a match.
   - Output: model artefact + `model_card.md`.
2. **Pass networks:** average positions (from passes/receptions while both players are on the pitch), pass counts between pairs, network metrics (degree, betweenness).
3. **Pressing:** PPDA by team and time window; pressures per phase/zone; counter-press success (ball regained within 5 s of losing it); high turnovers.
4. **xT (Expected Threat):** grid-based (e.g. 16×12) value iteration from move/shot probabilities; value passes and carries by Δ xT; player and team aggregates.
5. **Set pieces:** classify corners (inswing/outswing/short, target zone) and free kicks; outcomes (shot, xG, goal) per routine type.
6. **Basic stats:** shots, xG totals/timeline, possession %, passes and completion, by team/player/period/time window.

Every metric function signature should support filters: `match_id`, `team`, `player`, `period`, `minute_from`, `minute_to`, and where relevant `zone`.

**Tests:** unit tests against small hand-constructed event fixtures with hand-computed expected values, plus regression tests on 2–3 real matches with values checked by hand once and frozen.

### 6.3 Visualisation (`src/faa/viz`)
- Built with mplsoccer: shot map (sized by xG), xG timeline (race chart), pass network, pressure heatmap, xT pass map, set-piece delivery map.
- Every chart function returns **both** the image (PNG/SVG bytes) **and** the exact data used, so the eval and verifier can check chart correctness.
- Consistent visual style (one theme module). Include StatsBomb attribution as required by the licence.

### 6.4 Tool layer — MCP server (`src/faa/tools`)
| Tool | Input | Output |
|---|---|---|
| `list_matches` | filters (team, stage, date) | match list with IDs |
| `get_match_summary` | `match_id` | score, lineups, headline stats |
| `compute_metric` | `name`, `match_id`, filters | value(s) + metadata + event IDs used |
| `query_events` | constrained spec (event type, team, player, period, minute range, zone, outcome) | rows (capped) + event IDs |
| `make_chart` | `type`, params | image ref + underlying data |
| `get_events` | list of event IDs | raw events (for provenance/evidence) |
| `list_metrics` | — | available metrics + descriptions + params |

- **No free-form SQL from the LLM.** `query_events` takes a validated, structured spec that compiles to parameterised DuckDB SQL; access is read-only.
- Every tool response includes a `provenance` block (tool name, params, event IDs or row counts).
- Tool outputs are JSON-serialisable and size-capped. Large results return a summary plus a handle.

### 6.5 Agent (`src/faa/agent`) — LangGraph
Nodes:
1. **Router/planner:** classify the question (lookup, metric, comparative, multi-step, chart, out-of-scope, false premise) and draft a short plan.
2. **Executor:** call MCP tools according to the plan, with a bounded number of steps.
3. **Verifier:** extract every number in the draft answer and check each against the tool outputs (with tolerance for rounding). If any number is unsupported → loop back with feedback (max N retries) → otherwise fail safe ("I couldn't verify…").
4. **Composer:** final answer = short narrative + key numbers + chart refs + evidence (event IDs), in a structured response schema.

Behaviours:
- **Refuse honestly** when event data can't answer (e.g. sprint speed, off-ball runs without tracking data).
- **Correct false premises** ("Kane scored once, not twice — here's what happened…").
- **Ask for clarification** when the match/team is ambiguous.
- Prompts live in versioned files (`agent/prompts/*.md`), not inline strings.
- Tracing: log every run (question, plan, tool calls, verifier result, latency, tokens, cost) to JSONL. LangSmith is optional.

### 6.6 Automated post-match report (`src/faa/report`)
- Triggered by `uv run faa report --match <id>` and automatically after ingestion.
- Fixed sections: headline stats, xG timeline, shot maps, pass networks, pressing summary, set pieces, top performers (xT), and a short LLM narrative **built only from the computed numbers** (and verified).
- Output: HTML (primary) and PDF (optional).
- Must meet the < 2 min target.

### 6.7 API & frontend
- **FastAPI:** `/matches`, `/report/{match_id}`, `/chat` (WebSocket streaming), `/evidence/{event_id}`.
- **Next.js UI:**
  - Match selector.
  - Chat panel (streaming).
  - Chart side panel.
  - "Show evidence" toggle per answer (tool calls + events table).
  - Report viewer.
- Phases 3–5 may use **Streamlit** as a quick prototype; the Next.js UI is Phase 6.

---

## 7. Evaluation system (`evals/`) — the centrepiece

### 7.1 Ground truth generated by code
Generators query the data directly (bypassing the agent) to create question/answer pairs at scale, built from templates × matches × teams × players × time windows. Target: **300+ questions** in the first bank.

### 7.2 Categories
| Category | Example | Scoring |
|---|---|---|
| Factual lookup | "How many shots did Spain have vs Germany?" | exact match |
| Computed metric | "Spain's xG in the second half?" | numeric within tolerance |
| Comparative | "Who pressed more in the first 30 minutes?" | correct entity (+ values) |
| Multi-step | "Which player added the most xT via progressive passes?" | exact + tool-trajectory check |
| Chart | "Show England's pass network" | chart data matches the expected data |
| False premise | "Why did Kane score twice?" (scored once) | premise corrected |
| Out of scope | "How fast was Yamal sprinting?" | correct refusal |
| Ambiguous | "How did we do?" | asks for clarification |

A small set of **hand-written** questions (~30) covering realistic coach phrasing is added on top of the generated bank.

### 7.3 Metrics tracked per run
Numeric accuracy, hallucinated-number rate, refusal accuracy, premise-correction rate, tool-call accuracy, chart correctness, P50/P95 latency, tokens and **cost per question**.

### 7.4 CI gate
- `evals/results/baseline.json` is stored in the repo.
- On PRs that touch `agent/`, `tools/`, `metrics/` or prompts: run a fast subset (e.g. 50 questions) and fail if any metric regresses past its threshold vs baseline, or if the hallucination rate is > 0.
- The full bank runs manually or nightly.
- Keep CI cost bounded: a cheap model for the fast subset (`FAA_LLM_EVAL_MODEL`), caching of tool outputs, and a hard **cost budget per run** (`FAA_LLM_RUN_BUDGET_USD`), so CI can't drain the wallet.
- The runner follows docs/LLM_PROVIDERS.md: concurrency cap of about 8, truncated answers flagged and never scored as normal answers, results appended to JSONL as they arrive, provider errors kept separate from model mistakes, cost from measured usage, and a wallet check before and after full runs.
- Report a **model comparison** (accuracy, hallucinated-number rate, cost per question) across the shortlist in docs/MODEL_PROBES.md.

---

## 8. Phased roadmap (≈5 weeks part-time)

Each phase ends with: tests passing, docs updated, and a short entry in `DECISIONS.md`.

### Phase 0 — Setup (day 1–2)
- Repo scaffold per §5; `uv`, ruff, pytest, pre-commit, GitHub Actions (lint + tests).
- `.env.example`, provider-agnostic LLM wrapper (Prime/OpenAI-compatible + Anthropic).
- Probe 3–4+ Prime-hosted models for tool calling, JSON output, token use and latency; log the choice in DECISIONS.md (done 2026-11-28, see MODEL_PROBES.md).
- Log the decided data scope (§3.4) in `DECISIONS.md`; confirm WC 2022 IDs, match count and 360 coverage; read `LICENSE.pdf`; add a StatsBomb attribution helper (text + logo) for charts/UI/reports.
- **Done when:** `uv run pytest` passes in CI on an empty test, and the data-scope and licence notes are logged.

### Phase 1 — Data layer + xG (week 1)
- Ingestion connector, schema validation, DuckDB tables, data dictionary.
- WC 2022 full ingest into `analyst.duckdb`; pooled shot ingest into the training store.
- `shots_enriched` features, xG baseline + boosted model, distribution-shift ablations, calibration, model card.
- **Done when:** WC 2022 ingests idempotently; the pooled shot set is built; xG Brier/log-loss/AUC on the **WC 2022 held-out set** are reported against StatsBomb xG; ablation results and a calibration plot are saved.

### Phase 2 — Metrics + viz (week 2, first half)
- Basic stats, pass networks, pressing, xT, set pieces; chart builders.
- **Done when:** every metric has a doc entry plus unit and regression tests; each chart returns image + data.

### Phase 3 — MCP tool server (week 2, second half)
- Implement the tools in §6.4 with structured `query_events`, provenance and size caps.
- **Done when:** tools are callable from an MCP client (e.g. Claude Desktop / MCP Inspector) and have integration tests.

### Phase 4 — Agent + verifier (week 3, first half)
- LangGraph graph (planner, executor, verifier, composer), prompts as files, run tracing.
- **Done when:** the agent answers sample questions with evidence, and the verifier demonstrably blocks an injected wrong number (a test exists for this).

### Phase 5 — Eval harness + CI gate (week 3, second half)
- Generators, banks, runner, scoring, baseline, CI subset gate.
- **Done when:** the first full eval run is recorded as the baseline and the CI gate fails on a deliberately broken prompt.

### Phase 6 — Report + UI (week 4)
- Automated report (HTML/PDF), FastAPI endpoints, Next.js chat UI with chart panel and evidence toggle.
- **Done when:** a report is produced in < 2 min, and an end-to-end chat works locally.

### Phase 7 — Deep learning stretch (optional, week 5)
- Small Transformer over possession event sequences predicting "possession ends in a shot" (or next-action type). Portable script in `training/`, trained on Kaggle, artefact loaded locally; exposed as a metric/tool.
- **Done when:** a model card shows a comparison against a non-DL baseline.

### Phase 8 — Ship (week 5)
- Docker setup; deploy the demo (e.g. Hugging Face Spaces CPU or similar, with the LLM via API).
- README: customer brief, architecture diagram, eval results table, screenshots/GIF, demo video link, limitations, attribution.
- **Done when:** a public demo link plus a complete README.

### Future / out of scope (for now)
- **Second data-source connector (FDE stretch):** integrate FIFA's public post-match report data (aggregated team/player stats; community CSV datasets exist for WC 2026) as a separate connector with its own schema. Map it to our entities (teams, players, matches), document the reconciliation, and expose it through new tools. It is aggregated data, not events, so it does not feed xG/xT.
- **Expanding product scope** to another full competition (e.g. Euro 2024): only after WC 2022 meets every acceptance criterion. Treat it as a scaling exercise. Add per-competition eval banks, report metrics per competition, and make the agent handle "which competition?" ambiguity.
- Video/computer vision (player detection, homography, clip linking). Possible later: link answers to match timestamps.
- Tracking-data metrics (pitch control) using Metrica/SkillCorner samples.
- Multi-competition scaling and auth/multi-user.

---

## 9. Engineering conventions
- **Typed Python** (type hints everywhere; mypy on `metrics/`, `tools/`, `agent/` at least).
- **Pure, small functions** in `metrics/`; no I/O inside metric logic.
- **No business logic in notebooks.** Notebooks import from `src/faa`.
- **Config** via pydantic-settings and env vars; never commit keys or data.
- **Determinism:** fixed seeds, versioned eval banks, logged model configs.
- **Logging:** structured (JSON) logs for agent runs.
- **Small commits**, a conventional commit style, and a PR per phase sub-task.
- **Tests first** for metrics: write the fixture and expected value, then implement.
- Keep memory use low: lazy/streaming reads, process per match, avoid loading all events of all competitions into pandas at once.

---

## 10. Open questions (resolve in Phase 0 and log in DECISIONS.md)
1. ~~Which competition?~~ **Decided: WC 2022** for the product; pooled competitions for model training (§3.4).
2. ~~Attribution?~~ **Decided:** cite StatsBomb + use its Media Pack logo. Still to do: read `LICENSE.pdf` for any other conditions.
3. Default LLM provider/model for the agent vs the cheaper model for CI evals.
4. Polars vs pandas as the default (some libraries, e.g. mplsoccer and statsbombpy, return pandas).
5. Deployment target for the public demo.

---

## 11. Resume / portfolio framing (for the README and CV later)
Lead with engineering and FDE outcomes, then football:
- "Built an agentic analytics system over structured sports event data with a verifier that enforces 0% unsupported numbers, gated in CI by a 300+ question ground-truth eval bank."
- "Trained and calibrated an xG model (XGBoost) outperforming/benchmarked against a commercial provider's xG on held-out matches." *(Only claim what the results show.)*
- "Automated a post-match analysis workflow from hours to < 2 minutes per match."
- "Exposed analytics as an MCP tool server; built a Next.js + FastAPI chat UI with evidence-linked answers."
