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
  | §2.2 / preamble | StatsBomb asks users to register at statsbomb.com/resource-centre. | Done by the owner, 2026-12-01 (before the public demo). |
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
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted (extended by ADR-008)
- **Decision:** Agent code depends on the `faa.llm.LLMClient` protocol and neutral types (`Message`, `ToolSpec`, `ToolCall`, `ToolResult`, `LLMResponse`). The wrapper does one request/response turn. The agent (LangGraph, Phase 4) owns the tool loop.
- **Anthropic adapter details:**
  - Uses the official `anthropic` SDK (2.x) through `client.beta.messages.create`.
  - Sends server-side refusal fallbacks (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`). On models without fallbacks the request just runs on the requested model.
  - A `refusal` stop reason raises `LLMRefusalError`. The agent should turn that into an honest "can't answer".
  - Assistant turns keep Claude's raw content blocks and replay them unchanged, which keeps thinking blocks valid during tool loops.
  - Effort is passed through `output_config.effort`. Opus 5.5 defaults to `medium` when unset.
- ~~Groq and Azure OpenAI adapters raise `NotImplementedError`.~~ Replaced by the OpenAI-compatible adapter (ADR-008). A `ScriptedLLMClient` gives deterministic tests (e.g. the Phase 4 verifier test).
- Refusals are now returned with `stop_reason="refusal"` rather than raised, so their cost is still counted.

## ADR-006: Default LLM models (PLAN.md §10 Q3)
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Superseded by ADR-008
- **Proposal:** Agent model `claude-opus-5-5`. CI eval-subset model `claude-sonnet-5-5`. Both can be overridden with `FAA_LLM_MODEL` and `FAA_LLM_EVAL_MODEL`.
- **Why:** Opus 5.5 is the current default Claude model. A cheaper model keeps CI cost bounded (PLAN.md §7.4). Measure cost and accuracy on the first baseline (Phase 5) before settling. `claude-haiku-5-5` is cheaper still, but it has no server-side refusal fallback.

## ADR-007: Polars vs pandas (PLAN.md §10 Q4)
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Proposed (owner to confirm)
- **Proposal:** Polars is the default for our own transforms and the metrics layer, using DuckDB → Arrow → Polars with no copies. pandas is used only at library boundaries (statsbombpy returns, mplsoccer inputs), converted once at the edge.
- **Why:** Lower memory and lazy evaluation suit the 16 GB machine (PLAN.md §3.1).

## ADR-008: Prime Inference as default provider; model chosen by spec string
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted (model choice provisional until the Phase 5 eval)
- **Context:** The owner has prepaid credits on Prime Intellect Inference, which serves open-weight models through an OpenAI-compatible API (`https://api.pinference.ai/api/v1`) with per-token billing. The CLI is logged in as the owner's personal account. The wallet held about $3.15 on 2026-11-28, so cost control matters.
- **Decision:**
  - Models are named `"<provider>:<model id>"` (`FAA_LLM_MODEL`, `FAA_LLM_EVAL_MODEL`). Providers are `prime`, `anthropic`, `openai`, `groq` and `custom` (Azure OpenAI's v1 API goes through `custom`).
  - Anthropic keeps its native SDK. Every other provider goes through one OpenAI-compatible adapter (`openai` SDK). Switching provider is config only.
  - We keep our own thin wrapper instead of LangChain's `ChatOpenAI`. LangGraph nodes (Phase 4) call `faa.llm` directly, which keeps the cost meter, truncation flags, provenance and the verifier in our code and the same across providers.
  - **Defaults (provisional):** the agent uses `prime:openai/gpt-oss-120b`, and the CI eval subset uses `prime:deepseek/deepseek-v4.1-flash-1017`. `temperature=0` and `reasoning_effort=low` are always sent. `max_tokens` is 4096. The run budget is $0.50.
- **Why these models:** Both passed every hard probe case (docs/MODEL_PROBES.md).
  - `gpt-oss-120b` was the fastest strong model (0.9 s mean) and produced the fewest output tokens.
  - DeepSeek flash costs $0.044/M input. Agent traffic is input-heavy, so it is about 3.5× cheaper per eval question than gpt-oss-120b. It also handled the parallel tool calls.
  - The final agent model is picked from the shortlist on the Phase 5 eval bank (accuracy, hallucination rate, cost per question).
- **Alternatives:** Claude through the Anthropic API or the Prime gateway, kept as a comparison point for the README. Groq, OpenAI and Azure remain available through config.

## ADR-009: Probe-first policy and cost-safety rules
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted
- **Decision:** No model is used for real work (agent, report, eval runs) until it has passed `uv run faa llm probe` with a small budget, and its results are logged in docs/MODEL_PROBES.md. The probe covers serving, tool choice, grounded answers (no invented numbers), JSON routing and parallel calls, and records tokens, hidden reasoning, latency, truncation and measured cost.
- The cost-safety rules from the owner's Prime notes (caps, explicit temperature, truncation flags, JSONL-as-you-go, retries kept separate from model errors, measured cost, run budget, wallet check, `PYTHONUTF8=1` on Windows) are enforced in code. They are listed in docs/LLM_PROVIDERS.md.
- **Spend approval:** any run projected above **$1** needs the owner's OK first. The projection must use that model's own probe usage. This comes from the owner's pycode-rl pilot (2026-11-20): a `qwen3.6-35b-a3b` run was costed from DeepSeek's usage, used about 2.5× more tokens, and was heading for $1.3–1.5 when it was stopped at 33/80 attempts. Its 0.15 score came from truncation, not difficulty. This probe reproduced the token gap (4.3× DeepSeek's output tokens).
- **Evidence it matters:** `qwen3.5-9b` spent its whole 2,048-token cap on hidden reasoning, returned an empty answer and reported 0 reasoning tokens. `qwen3.6-35b-a3b` wrote 1,030 tokens to produce one JSON label.
- **Secret hygiene:** The owner's local `prime-inference-rules.md` contains the API key. It is git-ignored, and the key lives only in `.env` (also git-ignored). The committed docs/LLM_PROVIDERS.md is the key-free version of those rules.

## ADR-010: Slim the LLM layer
- **Date:** 2026-11-28 · **Phase:** 0 · **Status:** Accepted
- **Decision:**
  - **One shared client base:** `BaseClient` holds defaults, timing, SDK error mapping and cost once. Each adapter only translates requests and responses, and both gain `acomplete()`.
  - **One endpoint resolver:** `resolve_endpoint` / `require_endpoint` is shared by the factory and the catalogue.
  - **`MeteredClient` wrapper:** checks the budget, logs every call and caps concurrency for any client, so callers can't forget the cost rules.
  - **Probe split into a package:** `faa.llm.probe` (fixtures, cases with their graders, runner).
  - **Library over hand-rolled code:** tool arguments are validated with `jsonschema` (`ToolSpec.validate_args`).
  - **Shared number check:** it moves to `faa.agent.numbers` for the Phase 4 verifier.
- **Removed:**
  - the unused reasoning-effort flag;
  - the Azure provider and its settings (`custom` covers Azure's v1 API);
  - the unused message type tags and `raw_provider`;
  - the old `runlog` module.
- **Kept on purpose:**
  - **The native Anthropic adapter.** Current Claude models always think, and their thinking blocks must be replayed unchanged in tool loops. The refusal fallback is also native-only. Claude is additionally reachable through Prime's gateway.
- **Verified:** 59 offline tests pass. A live probe of `gpt-oss-20b` reproduced the earlier results (4/4 hard, the same soft miss) for $0.0004, and three concurrent async calls through `MeteredClient` worked.

## ADR-011: Read open-data JSON directly; drop statsbombpy
- **Date:** 2026-11-28 · **Phase:** 1 · **Status:** Accepted
- **Decision:** `faa.ingest.source.OpenData` reads the raw JSON files from `hudl/open-data` (the repository's new home; `statsbomb/open-data` redirects there). It caches each file as gzip under `data/raw/`, retries 429/5xx with backoff, and is thread-safe. `statsbombpy` is removed.
- **Why:**
  - statsbombpy reads the same files, but returns pandas frames with its own flattening.
  - It pulls in extra dependencies.
  - It doesn't give us control over caching, retries or concurrency, all of which the 16 GB machine needs.
  - Our own pydantic validation plus flattening is explicit and tested.
- **Consequences:**
  - WC 2022 raw JSON is cached (77 MB), so re-ingest works offline.
  - The training pool's raw JSON is **not** cached (several GB). Only the shot contexts are kept, which hold everything the xG features need.

## ADR-012: Shot freeze-frames, shootouts and penalties in xG
- **Date:** 2026-11-28 · **Phase:** 1 · **Status:** Accepted
- **Finding:** Every non-penalty StatsBomb shot carries an event freeze-frame (keeper and nearby players), in every competition checked back to 1974. 360 data is a separate, richer feed that covers only recent tournaments: 236 men's matches outside WC 2022.
- **Decision:** Keeper and defender features come from the event freeze-frame, so they are available for nearly the whole pool. PLAN.md §6.2's ablation (c) "360 vs non-360" becomes two checks:
  - **(c1)** the model with freeze-frame features vs the model without them;
  - **(c2)** a model trained only on matches that have 360 data vs one trained on all matches.

  Every WC 2022 test shot comes from a 360 match.
- **Shootouts** (period 5) are excluded from training, testing and every match statistic. They are not part of match xG, and StatsBomb's match scores exclude them.
- **Penalties** stay in the data, marked by `shot_type = penalty`. Results are reported both on all shots and on non-penalty shots.
- **Own goals** are not shots, so they don't appear in xG data. Match goal totals count them through `Own Goal For` events.

## ADR-013: Phase 1 derived tables
- **Date:** 2026-11-28 · **Phase:** 1 · **Status:** Accepted
- **Decision:** Phase 1 builds `shots_enriched` (features plus our xG and StatsBomb's xG). `possessions` and `passes_enriched` (PLAN.md §6.1) move to Phase 2, where the pressing, pass-network and xT metrics define exactly what they need. Phase 1's "Done when" criteria don't depend on them.

## ADR-014: xG model choice (Phase 1 complete)
- **Date:** 2026-11-28 · **Phase:** 1 · **Status:** Accepted
- **Decision:** The product uses `xgboost_main` with these settings:
  - trained on men's competitions only, all seasons;
  - freeze-frame features included;
  - hyperparameters fixed, with early stopping on a by-match validation split.

  It is stored in `shots_enriched.xg`. StatsBomb's xG stays alongside it as `statsbomb_xg` for comparison.
- **Evidence** (WC 2022 held-out test, docs/models/xg/MODEL_CARD.md):
  - **Log loss:** 0.2641, against 0.2715 for StatsBomb's xG and 0.2745 for our logistic baseline.
  - **AUC:** 0.840, against 0.830 for StatsBomb's xG.
  - **Against StatsBomb:** the match-bootstrap 95% interval for the log-loss difference is [−0.0143, +0.0001]. We claim "on par", not "better".
  - **Against our baseline:** significantly better ([−0.0182, −0.0029]).
- **Ablation outcomes that set the defaults:**
  - Adding women's data didn't help (0.2647), so the model is men's only.
  - Dropping pre-2010 (0.2659) or pre-2000 (0.2649) seasons scored the same as dropping the same number of random matches. The random twins scored 0.2652 ± 0.0007 and 0.2641 ± 0.0018, and both bootstrap intervals against the main model include zero. There is no detectable era effect, so all seasons are kept for the extra data.
  - Freeze-frame features gave the largest gain (0.2729 without them), so they are kept.
  - Training on 360 matches only was worse (0.2750, 4.8k shots), so all matches are used.
- **Phase 1 "Done when" (PLAN.md §8), all met:**
  - WC 2022 ingests idempotently, and goals reconcile with the official scores in all 64 matches.
  - The pooled shot set is built (99,411 shots, 79 competition-seasons).
  - Brier, log loss and AUC on WC 2022 are reported against StatsBomb's xG.
  - The ablations and the calibration plot are saved.
- **Resume line (PLAN.md §11):** "trained and calibrated an xG model (XGBoost) benchmarked against StatsBomb's xG on held-out matches, on par with it." Don't claim "outperforming": the interval includes zero.

## ADR-015: Metric conventions
- **Date:** 2026-11-29 · **Phase:** 2 · **Status:** Accepted
- **Signature:** every metric is a pure `(events, EventFilter) -> MetricResult`. `MetricResult` carries values, unit, filters, event IDs and details, which gives provenance by construction. `AnalystDB` (`src/faa/db.py`) is the only I/O.
- **Minutes:** filters use StatsBomb's elapsed `minute` ([from, to)), and chart labels use the match clock (elapsed + 1). So "first 30 minutes" = `minute_to=30`, and Messi's 22:xx penalty is labelled 23'.
- **Possession %:** pass share (a team's passes ÷ all passes), as FBref does. It's simple, transparent and available in every window.
- **Every team present:** each team in the match appears in `values`, with 0 when it has no events. Rates with a zero denominator are `None`, never 0.

## ADR-016: Event-based counter-press and high turnovers
- **Date:** 2026-11-29 · **Phase:** 2 · **Status:** Accepted
- **Context:** the first, possession-based versions gave 1 in 33–45 counter-press regains and 2 high turnovers per team in a match. StatsBomb only starts a new possession once the other team establishes control, so quick win-backs stay inside one possession (FINDINGS D11).
- **Decision:**
  - **Counter-press:** a loss is an incomplete pass, miscontrol, dispossession or failed dribble. It's regained if the team is back on the ball within 5 s in the same period. That gives 24–34% on real matches, in line with typical published counter-press rates.
  - **High turnovers:** ball-winning actions (successful recoveries, won interceptions, won tackles) at x ≥ 80.
- **PPDA:** follows Trainor (tackles, interceptions, fouls and failed challenges in the pressing team's attacking 60%; opponent passes in their defensive 60%).

## ADR-017: xT fitted on international tournaments, open play only
- **Date:** 2026-11-29 · **Phase:** 2 · **Status:** Accepted
- **Decision:** the 16 × 12 xT grid is fitted on 250 men's international tournament matches (WC 2018, Euro 2020/2024, Copa América 2024, AFCON 2023). These are the closest in style to WC 2022, which stays held out like the xG test set. **Open play only:** set-piece passes and non-open-play shots are excluded from fitting, and set-piece passes are not valued.
- **Why:**
  - The xG pool stored only shots, so xT needed its own move data. About 250 matches give 416k moves, plenty for 192 cells, at roughly a 1.5-minute download.
  - Including set pieces made a corner kick the WC 2022 final's top "threat" move.
- **Alternatives:** fitting on the full 2015/16 leagues (about 1,500 matches, a 6 GB download) for more data. That's worth revisiting only if the grid looks noisy.

## ADR-018: Chart style
- **Date:** 2026-11-29 · **Phase:** 2 · **Status:** Accepted
- **Colours:** the dataviz reference palette, validated with its script (team slots blue/orange; at most 3 routine colours on scatter-like maps, the rest grey "Other"). Outcome is never shown by colour alone: goals are filled, misses hollow.
- **Labels:** direct labels or legends, with lineup nicknames for names.
- **Data alongside the image:** every chart returns its exact data, which the verifier, evals and the Phase 6 UI will use. Phase 6 redraws charts interactively from that data. The PNGs are for reports.

## ADR-019: Tool layer: one registry, MCP 2.x low-level server
- **Date:** 2026-11-29 · **Phase:** 3 · **Status:** Accepted
- **One registry:** the seven tools live in `faa.tools.registry` as (pydantic input model with `extra="forbid"`, function). The MCP server (`faa.tools.server`) and, in Phase 4, the agent both call `call_tool`, so validation, provenance and caps exist exactly once.
- **Low-level `mcp.server.Server`, not `MCPServer`:** the SDK resolved to **mcp 2.3.0**, where `FastMCP` was renamed `MCPServer` and the decorator API changed. `MCPServer` builds schemas from function signatures, which would duplicate every pydantic model. The low-level server takes `on_list_tools`/`on_call_tool` callbacks and publishes each model's JSON schema as is.
- **Response shape:** `{"result", "provenance"}`. Provenance holds the tool, params, event IDs (100 inline; the rest behind a handle that `get_events` pages 50 at a time), row counts and the resolved filters. `query_events` returns at most 200 rows per call, and lists inside results are capped at 100.
- **Names:**
  - **Input:** case-insensitive teams; players by full name, common name or a unique surname.
  - **Output:** common names (StatsBomb's `player` is the full legal name, FINDINGS D12).
  - **Errors:** ambiguous or unknown names raise `ToolError`s that list the options.
- **Errors:** a `ToolError` becomes MCP `isError` with a message the agent can act on. Input validation errors are turned into the same readable form.
- **Phase 3 "Done when":** met.
  - Tools are callable from an MCP client: an in-process `mcp.Client`, and the real server as a stdio subprocess (as Claude Desktop and MCP Inspector launch it) on WC 2022 data.
  - Integration tests cover every tool.
  - Running the official Inspector CLI via `npx` was blocked by this session's permissions; the command is in TOOLS.md for the owner.

## ADR-020: How the agent reaches the tools
- **Date:** 2026-11-29 · **Phase:** 4 · **Status:** Accepted (owner's choice)
- **Decision:** the agent calls tools through one small interface (`ToolBackend`) with two interchangeable implementations:
  - **App:** an **MCP client**. It launches `faa tools serve` and talks to it over stdio, the same way Claude Desktop does. The tools run in their own process and could later move to another machine or serve other agents.
  - **Tests and eval runs:** **in-process** calls into `faa.tools.registry.call_tool`. These are faster, with no subprocess, and make the 300+ question eval runs cheaper to orchestrate.
- **Why both are safe:** both backends use the same registry, so validation, name resolution, provenance and size caps are identical. An integration test runs the agent through the MCP backend too.

## ADR-021: Agent design
- **Date:** 2026-11-29 · **Phase:** 4 · **Status:** Accepted
- **Graph:** LangGraph: planner → executor (at most 6 tool rounds) → composer → verifier. Out-of-scope and ambiguous questions skip the executor. Details: AGENT.md.
- **The verifier is deterministic code, not an LLM judge.**
  - **Supported numbers:** a number in the answer is supported only if it matches a number in the tool results, the question or the fixed product scope (2022, 64 matches), at the answer's own precision.
  - **Rounding vs arithmetic:** display rounding is allowed; arithmetic is not.
  - **Formats:** a tool `minute` also supports minute + 1 (the match clock). Ordinals and the number words two to twenty and "twice" are checked. Event UUIDs are ignored.
  - **Failure:** up to 2 retries with feedback, then a fail-safe "I couldn't verify…" answer.
- **Evidence is attached by code** from the tool results (tool, parameters, event IDs, charts), never written by the LLM.
- **The LLM sees results without the long event-ID lists** (`n_event_ids` stays), capped at 6,000 characters per result. This saves tokens, and the code keeps the IDs for evidence.
- **Executor nudge:** if the executor stops after only discovery tools on a question that needs facts, it gets one reminder to fetch them. The first pilot showed gpt-oss-120b stopping after `list_matches`.
- **Model:** `prime:openai/gpt-oss-120b` (ADR-008), `temperature=0`, `reasoning_effort=low`.
- **Pilot:** 8 sample questions, all verified first time, $0.021 in total, 1–10 s each.
- **Phase 4 "Done when":** met. The agent answers sample questions with evidence, and `test_verifier_blocks_injected_wrong_number_then_accepts_fix` shows the verifier blocking a wrong number. In the live pilot it also blocked a real hallucination.

## ADR-022: Per-role models, chosen by evals
- **Date:** 2026-11-29 · **Phase:** 4 · **Status:** Accepted; model assignments superseded by ADR-024
- **Decision:** each agent role can use its own model. The executor uses `FAA_LLM_MODEL`; the planner and composer use `FAA_LLM_PLANNER_MODEL` and `FAA_LLM_COMPOSER_MODEL` (or the `--planner-model` / `--composer-model` flags), defaulting to the executor's model. All roles share one cost budget.
- **For now, every role uses `prime:openai/gpt-oss-120b`.** Evidence from the 8-question pilot (MODEL_PROBES.md):
  - **gpt-oss-120b** was correct on 8/8 (and 6/8 on a rerun) at about $0.003 per question.
  - **qwen3.8-27b** was correct on 8/8 at 2× the cost and about 3× slower.
  - **gpt-oss-20b** got 4/8, with wrong answers that passed the verifier.
  - **DeepSeek Flash** was rate-limited by Prime.
- **Where a split could pay, to be measured in Phase 5:**
  - **Planner (10% of cost):** all three models classified 8/8 correctly, so a small model is the safest swap, but it saves at most about 10%.
  - **Composer (19%):** a stronger writer (qwen3.8-27b) could improve answers for about 20% more total cost, at a latency cost.
  - **Executor (71%):** this is the hardest role, tool choice plus filters. Keep a strong tool-user here.

  The biggest saving is token-side: smaller tool schemas and fewer rounds, not a cheaper model.
- **Selection rule:** Phase 5 runs the same eval subset across a few role combinations and picks by accuracy, hallucination rate, cost per question and P95 latency. Any run projected above $1 needs the owner's approval first.
- **Corrects ADR-008's reasoning:** "DeepSeek is about 3.5× cheaper" assumed equal token counts. Measured cost per answer must come from that model's own runs.

## ADR-023: Arithmetic tools and a claim-level verifier
- **Date:** 2026-11-29 · **Phase:** 4 · **Status:** Accepted
- **Context:** The agent couldn't answer "how much did it drop" or "across the tournament" without arithmetic, which the LLM may not do. The verifier only checked that a number existed somewhere in the tool results, so weak models passed it with misattributed numbers and reversed PPDA readings (FINDINGS A6).
- **Decision:**
  - **`compare_metric`:** a metric for two sides (windows, teams, players or matches), with `b_minus_a` and `pct_change` computed in code. For count metrics it also returns `window_minutes`, `per_90`, and a caution when the windows differ by more than 10%.
  - **`tournament_metric`:** a metric over many matches, ranked. Ratios are pooled from counts (PPDA = Σ opponent passes / Σ defensive actions), not averaged. Results are memoised per (metric, filter, options).
  - **`leader`** in `compute_metric`: highest, lowest and, for PPDA, `most_intense_press`.
  - **Verifier v2:** coordinates are not facts; each number must belong to the team or player written next to it; "X pressed more" must match `most_intense_press`.
  - **Filter coverage:** the planner lists the filters the question imposes; if no data call used one, the executor gets one nudge.
  - All the arithmetic is in `faa.metrics.aggregate` (pure, hand-tested).
- **Trade-off:** the attribution check uses a nearest-name heuristic, so it can reject a correct answer with unusual phrasing ("France conceded 3.11 xG"). The feedback tells the composer to write each value right after its owner. The replay over 96 logged answers found one such false alarm, which was fixed.

## ADR-024: One model for every role: gpt-6-luna, with gpt-oss-120b as fallback
- **Date:** 2026-11-29 · **Phase:** 4 · **Status:** Accepted (to be confirmed by Phase 5 eval rates)
- **Decision:** the planner, executor and composer all use `prime:openai/gpt-6-luna`. `FAA_LLM_EVAL_MODEL` uses it too. Fallbacks: ADR-025.
- **Evidence** (MODEL_PROBES.md, 2026-11-29 later):
  - 8/8 on the 8-question screen at $0.009, the cheapest of the nine models run.
  - 12/12 on the improved system at $0.024 for 12 (about $0.002 per question), 3–14 s.
  - gpt-oss-120b scored 8/8, then 10/12, at about 2× the cost.
- **Why no per-role split (owner's call, from these results):**
  - **Planner:** every model classified every question correctly, but at gpt-6-luna prices the planner costs about $0.0002 per question, so a cheaper planner saves nothing.
  - **Executor:** the failures (wrong filter, phantom chart, refusing a supported question) were executor failures, and gpt-6-luna had none.
  - **Composer:** its typical failure (reversed PPDA) is now caught by code (ADR-023). A Claude composer would cost about 15× the current whole-agent cost per question (Sonnet 5.5 probes at about 18× gpt-oss-120b) for no measured gain.
- **Revisit** if Phase 5 shows role-specific failures, for example composer writing quality or executor misses on harder multi-step questions. Per-role models stay supported (ADR-022).
- **Watch:** gpt-6-luna makes one tool call per turn (no parallel calls), so it takes more rounds; latency was still within the 15 s target. Gateway availability is a risk (DeepSeek v4.1 Flash was rate-limited on two days).

## ADR-025: Fallback chain for the app: gpt-6-luna → gpt-oss-120b → gemini-2.5-flash
- **Date:** 2026-11-29 · **Phase:** 4 · **Status:** Accepted
- **Decision:** `FAA_LLM_FALLBACK_MODELS=prime:openai/gpt-oss-120b,prime:google/gemini-2.5-flash`. `faa ask` uses `get_app_llm_client`, which moves down the chain on a provider failure and stays on the fallback for 5 minutes. Probes and evals don't fall back.
- **Order:**
  1. **gpt-oss-120b:** the only strong model in the screen that Prime hosts itself (`serving: hosted`), so it doesn't share the gateway route of gpt-6-luna. 8/8 on the screen, 10/12 on the improved system, about 2× gpt-6-luna's cost.
  2. **gemini-2.5-flash:** gateway, but a different upstream (Google), so an OpenAI-side outage doesn't take out both. Chosen over gemini-3.8-flash: both were 8/8 on the screen, but 2.5 cost $0.042 vs $0.072 for 8 questions and was faster (3.5–14.8 s vs 3.7–23.5 s). It was not run on the improved 12-question system.
- **Caveat:** "hosted" doesn't guarantee availability: DeepSeek v4.1 Flash is hosted and was rate-limited on two days.

## ADR-026: Eval harness layout and scoring rules
- **Date:** 2026-11-29 · **Phase:** 5 · **Status:** Accepted
- **Layout:** the code is the `faa.evals` package (bank schema, generators, hand-written cases, runner, scoring, CLI), so it is typed, tested and importable. `evals/` holds only artefacts: `banks/` (committed) and `results/` (only `baseline.json` committed). This replaces PLAN.md §5's `evals/generators/` and `evals/runners/` code folders.
- **Banks are committed** because they hold aggregate answers only (counts, xG, names), which ADR-003 §7 allows. No event IDs or coordinates.
- **Ground truth:** simple lookups by SQL; everything else by the tested metric code through the tool registry, bypassing the agent and the LLM.
- **Scoring heuristics** (all in `faa.evals.score`, unit-tested):
  - numbers within display tolerance anywhere in the answer or `key_numbers`, including number words ("once", "twice", "hat-trick");
  - comparatives: the expected team is the first of the candidates named; yes/no questions are judged by a leading "yes"/"no";
  - names match on the full name or surname, accents ignored.

  These can misjudge unusual phrasing ("France were out-pressed by Argentina" names France first). `faa eval score --show-wrong` lists every miss for inspection, and scoring can be re-run on stored answers without new LLM calls.
- **Runner:** one model, no fallback (ADR-025); concurrency 8; appends answers as they arrive and can resume; provider errors and budget stops are not scored; final answers are re-verified against re-run tool outputs to measure the hallucinated-number rate.
- **Spend control:** the projection comes from the model's own past answers. The run won't start above the budget, or above $1 without `--approved`.
- **CI gate and baseline:** deferred to the final phase (owner's call, 2026-12-01), so ongoing changes don't pay for gate runs. Done: ADR-034. The baseline is recorded then, from one full run on the final code. Until then, fixes are checked with targeted re-runs and free offline replays. When added, the gate triggers only on `agent/`, `tools/`, `metrics/` and prompt paths, never on frontend or docs.

## ADR-027: An LLM judge only for disputed misses; gemini-2.5-flash
- **Date:** 2026-11-29 · **Phase:** 5 · **Status:** Accepted
- **Decision:** code stays the primary scorer (numbers, status, charts, tool calls). An LLM judge re-checks only answers whose sole failed check is the entity check, which wording can fool. It may overturn a miss into a pass, never the reverse; overturns are listed for review. An optional `--quality` pass grades answers 1–5, reported separately.
- **Why not judge everything:** the bank's answers are checkable facts. A judge would add cost, run-to-run variance and its own errors (accepting "3.2" for 3.11), and make baseline comparisons noisy.
- **Model: `prime:google/gemini-2.5-flash`** (owner's call: no Sonnet, keep it cheap).
  - A different family from the agent (gpt-6-luna, OpenAI), so it isn't grading its own style. gpt-oss-120b was the other cheap option, but it is also an OpenAI model.
  - It passed every probe case and scored 8/8 as a whole agent; about $0.0003 per probe call ($0.30 / $2.50 per M).
  - Claude Sonnet 5.5 was considered and rejected on cost.
- **Spend:** the judge projects from its own past calls (judge logs, then probes) and has its own hard budget (default $0.10).

## ADR-028: Post-match report as one static HTML file; on demand for now
- **Date:** 2026-12-01 · **Phase:** 6 · **Status:** Accepted
- **Decision:** `faa report --match <id>` builds every section through the tool registry (same code and provenance as the agent) and renders one self-contained HTML file: charts and logo inlined, no scripts, so it can be emailed or opened offline. PDF is optional and not built yet.
- **Summary:** one LLM call (the app model, with fallbacks) writes it from the report's facts; the agent's verifier checks it; after two failed retries the report ships without it. A wrong number in a coach's report is worse than no summary.
- **Set-piece totals** were added to the `set_pieces` metric (`details.totals`, tested), so the report does no arithmetic of its own.
- **Deviation from PLAN.md §6.6:** not yet triggered automatically after ingestion. A new match needs xG scoring and derived tables first, and xG scoring runs over the whole WC 2022 feature set. With a fixed dataset, on demand is enough; the per-match pipeline is deferred to Phase 8.

## ADR-029: UI as a static Next.js export served by the API; progress streaming
- **Date:** 2026-12-01 · **Phase:** 6 · **Status:** Accepted
- **Decision:** the Next.js UI is a static export (`output: "export"`) that `faa api serve` serves from `frontend/out` on the same origin as `/api`. One server to run, no CORS.
- **Why:** with the UI on port 3000 and the API on 8000, Chromium's local-network-access checks intermittently blocked the cross-port fetch ("Permission was denied for this request to access the loopback address space"). Same origin removes the problem and simplifies the demo.
- **Streaming:** the chat WebSocket streams the agent's progress (stages, plan, tool calls and results, verifier verdicts), not answer tokens. The answer must pass the verifier before it is shown; streaming draft tokens would show numbers that might be rejected.
- **Agent tools:** the agent uses the MCP client (ADR-020); read-only endpoints call the tool registry directly (no LLM).
- **Budget:** $0.05 hard cap per question, the app model with fallbacks (ADR-025).

## ADR-030: Football visuals replayed from the event data, not footage
- **Date:** 2026-12-01 · **Phase:** 6 · **Status:** Accepted
- **Context:** the owner wanted an opening like "Messi kissing and lifting the trophy". Broadcast footage and agency photos are copyrighted, a player's likeness is protected (an AI lookalike too), and FIFA protects the trophy, emblem and mascot as brand assets. The repo and demo are public.
- **Decision:** every animation is drawn from StatsBomb coordinates: the final's winning penalty as the intro, seven moments as replays, and the agent's progress as a passing move. Generic decoration only (confetti, pitch, dots); no trophy, faces, logos or video. "Data: StatsBomb" stays on every view.
- **Licence:** moments are served on demand, a few events each (`GET /api/moments`), not bundled into the static UI (ADR-003).
- **Accessibility:** the intro is skippable and off for reduced motion; replays show a still until hovered.

## ADR-031: Country flags as bundled SVGs; kit colours chosen to avoid clashes
- **Date:** 2026-12-01 · **Phase:** 6 · **Status:** Accepted
- **Decision:** flags appear in the match picker, the chat scoreboard, the moments reel, answer key numbers, the intro caption and the report header. They are the MIT-licensed `flag-icons` 7.5.0 SVGs for the 32 teams, bundled in `src/faa/assets/flags` (licence alongside) and served by `GET /api/flags/{code}.svg`; the report inlines them. One table, `src/faa/assets/teams.json`, maps StatsBomb team names to flag codes, approximate kit colours and flag colours, for both the UI (`GET /api/teams`) and Python.
- **Why not emoji:** Windows does not draw flag emoji (Chrome and Edge show "AR" for 🇦🇷), and the owner's machine is Windows. A native `<select>` can't show images, so the match picker is a custom searchable listbox.
- **Licence:** national flags are public domain; no FIFA or federation crests, logos or kit designs are used, only plain colours.
- **Kit colours:** `faa.teams.kit_colors(attack, defend)` (pure, tested over all 992 pairings) keeps the attacking team's home colour unless it vanishes on the grass (Mexico's green), switches the defending team to its alternate on a clash (Morocco v Portugal: both red), falls back to white bibs when neither kit clears the gap (Qatar v Croatia), and picks a keeper colour apart from both. The rule is an OKLab distance: at least 25 between teams and 12 from the pitch. Dark kits get a light halo on their pass lines.
- **Report cache:** the summary is stored as `<id>.narrative.json` next to the cached page. When the page layout changes (`RENDER_VERSION`), a cached page is rebuilt from the data and the stored summary for free, instead of a new LLM call. The six existing cached pages were migrated by extracting their summaries.

## ADR-032: Always-on public deployment; chat spend and rate limits
- **Date:** 2026-12-01 · **Phase:** 8 · **Status:** Accepted
- **Hosting:** Oracle Cloud Always Free (A1 Flex, 2 OCPUs, 12 GB, London) instead of a free PaaS tier, which sleeps and takes 30–60 s to wake. The account stays on the free tier (no Pay As You Go), so it cannot be billed; the cost is Oracle's idle-reclaim rule. Fallback: Hetzner (about €5 a month). Region: London, between India, Europe and the US; the LLM calls dominate latency anyway. PLAN.md §10 Q5 resolved.
- **Domain:** `pitchbrief.online` for one year (₹137) as a stand-in until the owner picks a personal `.com`; moving takes one DNS record and one Caddy line. Cloudflare DNS (grey cloud first, so Caddy can get certificates; proxy later).
- **Stack:** one Docker image (UI static export + FastAPI), Caddy for HTTPS, `docker compose` on the server. Code is deployed from `git archive HEAD`; data and keys are mounted, never in the image or git.
- **Licence (ADR-003 §1.2.1):** the database lives only on our server. The API serves aggregates and the few event fields that back a claim; nothing is downloadable in bulk. AI-training crawlers are blocked in Cloudflare.
- **Chat limits (owner's numbers):** $0.50 per visitor per UTC day and 10 questions per visitor per rolling hour, all configurable. Added on our side: a $2.00 site-wide daily cap (many visitors × $0.50 would otherwise be unbounded) and at most 10 questions running at once. Questions are reserved at the per-question cap ($0.05) and settled at measured cost, so parallel sockets can't exceed the limits; spend checks allow at most one question's overshoot. The Prime wallet is prepaid, the final backstop.
- **Visitor identity:** a salted hash of the IP, taken from `CF-Connecting-IP` only when the request comes from Cloudflare's published ranges (Caddy `trusted_proxies`), else the socket address, so the header can't be spoofed to dodge limits.

## ADR-033: Exact-match answer cache, not a semantic one
- **Date:** 2026-12-01 · **Phase:** 8 · **Status:** Accepted
- **Decision:** the chat looks a question up by its normalized text (case, spacing, curly quotes and trailing punctuation ignored) before the agent runs. Only verified answers (`answered`, `premise_corrected`) are stored, with their progress events so the UI's move still plays. Cached answers cost nothing and don't count toward the visitor's limits.
- **Why not semantic:** near-identical questions often have different answers ("…in the final?" vs "…in the semi-final?", France's xG vs Argentina's). Serving the nearest neighbour would show unverified numbers for the wrong match, breaking rule 1. The saving would also be small: about $0.002 a question against a $2 daily cap.
- **Why not Redis:** one app process on one server. SQLite on the server's disk (like the usage ledger) survives restarts with nothing extra to run.
- **Invalidation:** every entry carries a fingerprint of the agent, tools, metrics, models and LLM code and prompts, the model chain and effort, and the database's size and modification time. A different fingerprint is never served, and old rows are pruned at start.
- **Pre-warm:** `faa api warm-cache` asked the 4 start-screen examples and the 7 moment questions once at launch (about $0.02, owner-approved), since visitors send exactly that text. The examples now come from one list (`GET /api/examples`).
- **No warm-up on deploys (owner's call, 2026-12-01):** after a fingerprint change the cache refills naturally: the first visitor per question gets a live answer, later visitors the cached one. Re-warming each deploy would cost time and money for little gain.

## ADR-034: Eval gate: baseline, regression by flips, acceptance targets
- **Date:** 2026-12-01 · **Phase:** 8 · **Status:** Accepted
- **Baseline:** one full run of the v2 bank on code `f16e608` (gpt-6-luna): 356/356 right, 0% invented numbers, 100% evidence, P95 16.7 s (non-chart), $0.585. `baseline.json` keeps the summary and each question's pass/fail (ids and booleans only). Sanity-checked: the scorer rejects all 328 corrupted answers.
- **Candidate on pull requests: a fixed 60-question stratified subset** (~$0.10), compared question by question with the baseline. More than 2 flips (right before, wrong now) fails; 2 allow for sampling noise. Rates need the full bank, so the subset is held only to the hard limits (invented numbers, evidence, latency, cost). The full bank runs on demand, before releases and to re-baseline (~$0.60). Owner's call: subset per pull request, full run occasionally.
- **Targets:** PLAN.md §1.4, plus a cost cap of $0.005 a question. **Latency target 15 s → 20 s (owner's call):** the baseline's P95 was 16.7 s with 8 questions in flight on one provider, which inflates latency; single live questions took 8.8–9.6 s.
- **When it runs: locally, before shipping answer-affecting changes** (`src/faa/{agent,tools,metrics,models,llm,evals}`, the bank), not on every pull request. The first CI run showed why: GitHub's runners rebuild the data and retrain xG, and the retrained model's slightly different xG flipped 6 of the 60 answers against the bank (FINDINGS P14). Making CI byte-identical to production (pulling the model and database from our server) was judged not worth it for this project (owner's call, 2026-12-01). The workflow is kept as a manual run.
- **Data in CI (ADR-003), for manual runs:** built from StatsBomb's public repo by `evals/ci/build_data.sh` and kept in the repository's private Actions cache; never committed or published. Fork pull requests get neither the cache nor the key.

## ADR-035: Cost and model-call counts stay on the server
- **Date:** 2026-12-02 · **Phase:** 8 · **Status:** Accepted
- **Decision:** answers sent to the browser carry only an allow-list of the fields the UI shows (question, status, answer, key numbers, category, evidence, charts, verified, response time, cache flags). Cost, model calls, token counts, verifier attempts and the agent's debugging fields are not sent, and the UI shows only the response time (owner's call). An allow-list makes any new internal field private by default. The server still measures all three for the spend limits (ADR-032), the cache and the logs; evals and `faa ask` keep them.
- **Why:** they don't help a visitor, and "this answer cost $0.0019 in 5 calls" tells someone exactly how to run the bill up. Removing them from the payload too, not just the screen, because the raw response is visible in the browser's developer tools.

## ADR-036: Replies to clarifying questions, and player rankings
- **Date:** 2026-12-04 · **Phase:** 8 · **Status:** Accepted
- **Problem (owner's test on the live site):** "Who was the best player?" → "What should best mean?" → "highest xG" → "player, team or shot?" → "player" → "What would you like to know about a player?". Each message was answered on its own, so every reply to a clarifying question was a dead end. Asked in full, the agent found Messi's 6.74 xG but couldn't say he led: `tournament_metric` ranked teams (players only for xT).
- **Follow-ups:** when the last answers were clarifying questions, the UI sends them with the next message as `thread` (oldest first, at most 3 turns of 500 characters). The server spells it out as one question: the original, what was asked, the replies (`faa.api.followup`). Kept in the browser rather than per socket, because Cloudflare closes idle WebSockets after about 100 s and a reply can take longer. Only clarifications chain; a reply after a full answer is a new question, as before. Replies are never served from or stored in the answer cache: "player" means something different in every thread.
- **Player rankings:** `by: "player"` on `compute_metric` and `tournament_metric` credits a team metric's counted events to the player on each (`faa.metrics.players.by_player`) for shots, shots on target, goals, xG, passes, pressures, high turnovers and box entries (xT already had it). Rates and offsides are refused: an offside pass names the passer, not the player caught offside. A player's `per_match` is over the matches they played (lineups), not only those where they had an event. Scouting an opponent's players ("who carries their xG threat?") is routine analyst work, not just a fan question.

## Open questions carried forward
- **PLAN.md §10 Q5 (deployment target):** resolved by ADR-032 (Oracle Always Free + Cloudflare).
