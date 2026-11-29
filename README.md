# Football Analyst Agent

An AI analyst assistant for a football club's analysis department. It ingests StatsBomb open event data, computes metrics with tested code and self-trained models (xG, xT, pressing, pass networks, set pieces), generates a post-match report automatically, and answers follow-up questions through an LLM agent that returns charts and cites the events behind every claim.

> **Status:** Phase 2 complete: tested metrics (basic stats, pressing, pass networks, xT, set pieces) and six charts that return image + data. Phase 1: WC 2022 data layer, and an xG model on par with StatsBomb's xG on the held-out World Cup (see the [model card](docs/models/xg/MODEL_CARD.md)). Everything learned so far: [docs/FINDINGS.md](docs/FINDINGS.md). LLM layer is provider-agnostic (Prime Inference by default; Anthropic, OpenAI, Groq, and any OpenAI-compatible server). See [docs/PLAN.md](docs/PLAN.md), [docs/DECISIONS.md](docs/DECISIONS.md) and [docs/LLM_PROVIDERS.md](docs/LLM_PROVIDERS.md).

## The customer brief

After every match, a performance analyst pulls the same stats, rebuilds the same charts, finds the key moments and writes a report for the coaches. That takes hours. Coaches then ask follow-ups ("Why did our press drop after 60'?"), and each one needs more manual digging.

The pain points are repetitive work, slow turnaround, and no easy way to check where a number came from.

This project automates the repeatable report and gives analysts a chat assistant for follow-ups that is fast, cites its evidence, and never invents numbers.

**Core rule:** the LLM never does arithmetic and never states a number it did not receive from a tool. A verifier checks every number in a draft answer against the tool outputs before the answer is returned.

## Scope

- **Product:** FIFA World Cup 2022 (64 matches, all with StatsBomb 360 data).
- **Model training:** shots pooled from many StatsBomb open-data competitions. WC 2022 is always the held-out test set.

## Quick start

```bash
uv sync                 # install
uv run pytest           # tests
uv run ruff check . && uv run ruff format .
uv run faa --help
```

Copy `.env.example` to `.env` and add an API key before using the agent.

## Data and attribution

Data: StatsBomb.

<img src="src/faa/assets/statsbomb_logo.png" alt="StatsBomb logo" height="32">

This project uses [StatsBomb Open Data](https://github.com/statsbomb/open-data) under the StatsBomb Public Data User Agreement. It is a non-commercial research and portfolio project. Any analysis or conclusions here are not necessarily the opinions or analytical insights of StatsBomb. The raw data is not redistributed in this repository.
