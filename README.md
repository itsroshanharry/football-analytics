# Football Analyst Agent

An AI analyst for a football club's analysis department. Ask about any match of the 2022 World Cup in plain English, and it gives **evidence-cited answers**: numbers computed by tested code and self-trained models, a chart when one helps, and the StatsBomb events behind every claim. It also writes the post-match report.

**Live demo: [pitchbrief.online](https://pitchbrief.online)**

> **Core rule:** the language model never does arithmetic and never states a number it did not get from a tool. A code verifier checks every number in a draft answer before anyone sees it; if a number can't be verified, the answer is withheld.

<!-- DEMO VIDEO: a short walkthrough recording goes here. -->
**Demo video:** coming soon.

![The start screen: example questions and great moments of the 2022 World Cup, replayed from StatsBomb event data](docs/images/ui/start.png)

## What it does

| | |
|---|---|
| ![The agent working: each tool call is a pass up the pitch](docs/images/ui/agent-working.png) | ![A verified answer with its chart and the evidence behind it](docs/images/ui/answer.png) |
| **The agent at work.** Its progress plays as a passing move: the plan, a pass for each tool call, a shot when the answer is written, a goal when the verifier approves it. | **A verified answer.** Every number is traced to a tool call and the StatsBomb events behind it; the chart it drew appears alongside. |
| ![The post-match report for the final](docs/images/ui/report.png) | ![The opening: the final's winning penalty, replayed from the data](docs/images/ui/intro.png) |
| **Post-match report.** Headline stats, chances, pass networks, pressing, set pieces and top performers, with a summary whose numbers are checked like the chat's. | **Replayed from data, not video.** The intro and the moments reel are drawn from StatsBomb coordinates: no footage, photos or likenesses. |

Dark mode follows the system setting ([screenshot](docs/images/ui/start-dark.png)).

## The customer brief

After every match, a performance analyst pulls the same stats, rebuilds the same charts, finds the key moments and writes a report for the coaches. That takes hours. Coaches then ask follow-ups ("Why did our press drop after 60'?"), and each one needs more manual digging. The pain points: repetitive work, slow turnaround, and no easy way to check where a number came from.

This project automates the repeatable report and gives analysts a chat assistant for follow-ups that is fast, evidence-cited, and doesn't invent numbers. It is framed as a Forward Deployed Engineer engagement: understand the analyst's workflow, build the tools they would trust, and measure it.

## How it works

```mermaid
flowchart LR
    Q[Question] --> P[Planner<br/>LLM]
    P --> E[Executor<br/>LLM + tools]
    E <-->|MCP| T[9 read-only tools]
    T --> M[Tested metrics<br/>xG, xT, PPDA, pass networks, set pieces]
    T --> D[(DuckDB<br/>WC 2022 events)]
    E --> C[Composer<br/>LLM]
    C --> V{Verifier<br/>code}
    V -->|every number backed| A[Answer + evidence + chart]
    V -->|unsupported number| C
```

- **Planner → executor → composer → verifier** (LangGraph). The planner decides what to fetch, the executor calls tools, the composer writes the answer, and the verifier (plain code, no LLM) checks that every number appears in a tool output, belongs to the team or player it's written next to, and gets the direction of PPDA right. A rejected draft goes back for a rewrite, up to twice, then is withheld.
- **Tools over MCP:** nine provenance-carrying, read-only tools (`compute_metric`, `compare_metric`, `tournament_metric`, `query_events`, `make_chart`, ...). There is no free-form SQL: `query_events` takes a validated structured spec. Arithmetic across results (differences, per-90 rates, rankings) is done by tools, not the model. See [docs/TOOLS.md](docs/TOOLS.md).
- **Metrics are pure functions**, unit-tested against hand-computed fixtures and documented in [docs/METRICS.md](docs/METRICS.md).
- **Self-trained models:**
  - **xG:** XGBoost on 65,125 shots from 17 other StatsBomb competitions, with freeze-frame geometry. On the held-out 2022 World Cup (1,453 shots) it **performs on par with StatsBomb's own xG**: log loss 0.2641 vs 0.2715, ROC-AUC 0.840 vs 0.830, a gap that is not significant at 95% by a match bootstrap. [Model card](docs/models/xg/MODEL_CARD.md).
  - **xT:** a 16×12 expected-threat grid fitted by value iteration on 416k open-play moves.
- **Provider-agnostic LLM layer:** one setting picks the model (`prime:`, `anthropic:`, `openai:`, `groq:`, or any OpenAI-compatible server), with a fallback chain. Every model is probed cheaply before use; the choice is in [docs/MODEL_PROBES.md](docs/MODEL_PROBES.md).

## Measured, not assumed

| | |
|---|---|
| **Accuracy** | **356/356 (100%)** on the eval bank in the baseline run, across all eight categories: lookups, metrics, comparisons, multi-step, charts, false premises, out-of-scope and ambiguous questions. Scored by code against ground truth from SQL and the metric code (the scorer rejects all 328 deliberately corrupted answers). The first run, before fixes, scored 91.6%. The bank is templated and the system was tuned on it, so it measures regressions rather than the ceiling on real questions. [evals/README.md](evals/README.md) |
| **Invented numbers** | 0%: the verifier blocks them, and re-checking every final answer against re-run tools found none. |
| **Evidence-cited** | 100% of numeric answers carry the tool calls behind them, with the StatsBomb event IDs wherever events back the claim. |
| **Latency** | median 11.4 s, P95 16.7 s (non-chart), with 8 questions in flight at once; a single live question takes about 9 s. |
| **Cost** | $0.0016 per question ($0.58 for the full 356-question run). |
| **Regression gate** | Before a change to the agent, tools, metrics or prompts ships, a fixed 60-question subset (`faa eval run --subset 60`, ~$0.10) is compared with the baseline: the gate fails on more than 2 questions flipping from right to wrong, or on any acceptance target (no invented numbers, full evidence, P95 under 20 s, cost under $0.005 a question). [ADR-034](docs/DECISIONS.md) |
| **Tests** | 306 unit and integration tests; CI runs them on every push, plus ruff and mypy. |

Everything learned along the way (data quirks, model results, LLM behaviour, the false alarms the verifier raised and how they were fixed) is in [docs/FINDINGS.md](docs/FINDINGS.md); every decision, with its reasons, in [docs/DECISIONS.md](docs/DECISIONS.md).

## Running in public

The demo runs on one always-on server (Oracle Cloud's free tier), behind Cloudflare, with HTTPS by Caddy. A public chat that calls a paid model needs guards:

- **Spend and rate limits:** $0.50 per visitor per day, 10 questions per visitor per hour, $2.00 for the whole site per day, 10 questions at once; all configurable. Visitors are identified by a salted hash of their IP.
- **An exact-match answer cache:** verified answers are stored by question text and served instantly and free. It is deliberately not semantic: "...in the final?" and "...in the semi-final?" read alike but have different numbers. Entries are tied to a fingerprint of the code, prompts, model and data, so a change never serves a stale answer.
- **Only Cloudflare can reach the server**, and the StatsBomb data stays on it: the site shows aggregates and the few event fields that back a claim, never the raw data.

Details: [docs/DEPLOY.md](docs/DEPLOY.md).

## Gallery: the 2022 World Cup final

Every chart is generated by `uv run faa viz render`. Each one also returns the exact data it draws, so the agent's answers and the charts can't disagree.

| | |
|---|---|
| ![Shot map](docs/images/wc2022-final-argentina-france/shot_map.png) | ![xG race](docs/images/wc2022-final-argentina-france/xg_timeline.png) |
| **Shot map:** size = xG (our model), goals filled | **xG race:** cumulative xG, goals on the match clock |
| ![Pass network](docs/images/wc2022-final-argentina-france/pass_network_argentina.png) | ![Pressure heatmap](docs/images/wc2022-final-argentina-france/pressure_heatmap_france.png) |
| **Argentina pass network** until the first substitution | **France pressures** by zone |
| ![xT moves](docs/images/wc2022-final-argentina-france/xt_moves.png) | ![Corners](docs/images/wc2022-final-argentina-france/corners.png) |
| **Top open-play moves** by expected threat added | **Corner deliveries** by type, and which led to a shot |

## Run it yourself

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 22 (for the UI) and an API key for one LLM provider.

```bash
uv sync                                # install
cp .env.example .env                   # then add an API key and pick FAA_LLM_MODEL
uv run faa ingest                      # download WC 2022 from StatsBomb open data into DuckDB
uv run faa xg build-data && uv run faa xg train && uv run faa xg score   # train xG (downloads ~2,600 matches: slow), score the shots
uv run faa xt build-data && uv run faa xt fit                             # fit the xT grid
uv run faa metrics build               # derived tables (possessions, enriched passes)

uv run faa ask "Who pressed more intensely in the final, by PPDA?"        # the agent, in the terminal
uv run faa report --match 3869685      # the final's post-match report (HTML)
cd frontend && npm install && npm run build && cd ..
uv run faa api serve                   # API + UI on http://127.0.0.1:8000
```

Tests and checks: `uv run pytest -m "not network"`, `uv run ruff check .`, `uv run mypy`. All commands: [CLAUDE.md](CLAUDE.md).

## Stack

Python 3.12, uv, DuckDB, Polars, scikit-learn, XGBoost, mplsoccer, the MCP Python SDK, LangGraph, FastAPI; Next.js and TypeScript for the UI; pytest, ruff, mypy, GitHub Actions; Docker, Caddy and Cloudflare for the deployment.

## Documentation

| Doc | What's in it |
|---|---|
| [PLAN.md](docs/PLAN.md) | Architecture, specs, phases, acceptance criteria |
| [AGENT.md](docs/AGENT.md) | The agent graph, prompts and verifier |
| [TOOLS.md](docs/TOOLS.md) | The MCP tools and their provenance |
| [METRICS.md](docs/METRICS.md) | Every metric's definition and tests |
| [REPORT.md](docs/REPORT.md) | The post-match report |
| [UI.md](docs/UI.md) | The web app and its visuals |
| [DEPLOY.md](docs/DEPLOY.md) | Hosting, limits, cache, security |
| [evals/README.md](evals/README.md) | The eval bank, scoring and results |
| [DECISIONS.md](docs/DECISIONS.md) | Decision records (ADRs) |
| [FINDINGS.md](docs/FINDINGS.md) | What was learned, with evidence |

## Data and attribution

Data: StatsBomb.

<img src="src/faa/assets/statsbomb_logo.png" alt="StatsBomb logo" height="32">

This project uses [StatsBomb Open Data](https://github.com/statsbomb/open-data) under the StatsBomb Public Data User Agreement. It is a non-commercial research and portfolio project. Any analysis or conclusions here are not necessarily the opinions or analytical insights of StatsBomb. The raw data is not redistributed in this repository or by the demo. Country flags are from [flag-icons](https://github.com/lipis/flag-icons) (MIT).

## Licence

The source code is released under the [MIT License](LICENSE), © 2026 Roshan Kumar Kola. StatsBomb data and the outputs derived from it (charts, screenshots, reports, the eval bank's answers and model results) are not covered by it: they remain under the StatsBomb Public Data User Agreement, including its non-commercial condition ([NOTICE](NOTICE)).
