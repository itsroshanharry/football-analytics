# Model probe results

Probes are run with `uv run faa llm probe` (see [LLM_PROVIDERS.md](LLM_PROVIDERS.md)). Raw logs are in `logs/probes/` (git-ignored). Newest run at the top.

---

## 2026-11-29 (later): Catalogue sweep, probes and whole-agent screen

**Catalogue.** `faa llm models --no-hosted-only` lists 113 tool-calling models: 24 hosted by Prime and 89 through Prime's gateway, including Claude (Haiku 4.5 to Fable 5.2), GPT-5/6 and Gemini.

**Probes** (5 cases, $0.05 cap per batch, $0.06 in total):

| Model (`prime:` …) | $/M in / out | Hard | Parallel | Mean latency | Cost, 5 cases | Notes |
|---|---|---|---|---|---|---|
| `openai/gpt-6-luna` | 0.10 / 0.50 | 4/4 | ➖ one call | 1.6 s | $0.00020 | Gateway |
| `openai/gpt-5.6-luna` | 0.20 / 1.20 | 4/4 | ✅ | 1.6 s | $0.00048 | |
| `openai/gpt-5.4-nano` | 0.20 / 1.25 | 4/4 | ✅ | 2.5 s | $0.00057 | |
| `openai/gpt-5-mini` | 0.25 / 2.00 | 4/4 | ✅ | 3.2 s | $0.00129 | |
| `google/gemini-2.5-flash` | 0.30 / 2.50 | 4/4 | ✅ | 1.5 s | $0.00153 | |
| `google/gemini-3.8-flash` | 0.75 / 3.75 | 4/4 | ✅ | 1.7 s | $0.00183 | |
| `google/gemini-3-flash-preview` | 0.50 / 3.00 | 4/4 | ✅ | 2.4 s | $0.00311 | 663 hidden tokens |
| `deepseek/deepseek-v4-flash` | 0.44 / 1.32 | 4/4 | ✅ | 1.4 s | $0.00166 | |
| `deepseek/deepseek-v4.1-flash-1017` | 0.044 / 0.70 | 4/4 | ✅ | **14.8 s** | $0.00033 | Served again, but slow |
| `minimax/minimax-m3` | 0.30 / 1.20 | 4/4 | ✅ | 0.7 s | $0.00130 | |
| `anthropic/claude-haiku-4.5` | 1.00 / 5.00 | 4/4 | ✅ | 9.6 s | $0.00724 | |
| `anthropic/claude-sonnet-5.5` | 2.00 / 10.00 | 4/4 | ✅ | 1.4 s | $0.01106 | 18× gpt-oss-120b per probe |
| `anthropic/claude-opus-5.5` | 4.00 / 20.00 | 4/4 | ✅ | 1.6 s | $0.02226 | 36× |
| `moonshotai/kimi-k2.5` | 0.60 / 3.00 | 3/4 | ✅ | 0.7 s | $0.00125 | JSON wrapped in a code fence |
| `z-ai/glm-4.7-flash` | 0.07 / 0.40 | 3/4 | ✅ | 11.4 s | $0.00114 | Router truncated: 2,048 hidden tokens |
| `mistralai/mistral-small-2603` | 0.165 / 0.66 | 3/4 | ✅ | 1.4 s | $0.00075 | Called a tool instead of answering |

**Whole-agent screen** (the 8 pilot questions; one model in every role; prompts v4; graded by reading each answer):

| Model | Correct | Cost for 8 | Time per question | Misses |
|---|---|---|---|---|
| **`openai/gpt-6-luna`** | **8/8** | **$0.009** | 3.5–11.6 s | |
| `openai/gpt-5.6-luna` | 8/8 | $0.021 | 3.3–15.1 s | |
| `openai/gpt-oss-120b` | 8/8 | $0.024 | 1.3–10.4 s | |
| `google/gemini-2.5-flash` | 8/8 | $0.042 | 3.5–14.8 s | |
| `google/gemini-3.8-flash` | 8/8 | $0.072 | 3.7–23.5 s | |
| `deepseek/deepseek-v4-flash` | 8/8 facts, 6/8 status | $0.067 | 3.4–27.3 s | Labelled two plain answers `premise_corrected` |
| `openai/gpt-5.4-nano` | 6/8 | $0.027 | 3.7–34.4 s | Reversed PPDA; a different xG (2.76) than our model's 3.11 |
| `openai/gpt-5-mini` | 6/8 | $0.040 | 6.5–24.9 s | Claimed a chart it never made; PPDA from the wrong filter |
| `deepseek/deepseek-v4.1-flash-1017` | 2/8 | n/a | 20–95 s | 5 rate-limited, 1 failed safe |

**Validation on the improved system** (12 questions: the 8 plus four needing the new tools; prompts planner v3, executor v5, composer v5; verifier v2):

| Model | Correct | Cost for 12 | Time per question | Misses |
|---|---|---|---|---|
| **`openai/gpt-6-luna`** | **12/12** (one incomplete) | **$0.024** | 3.1–13.5 s | "Did France's press drop?" answered with pressure counts (90 → 104), not PPDA |
| `openai/gpt-oss-120b` | 10/12 | $0.048 | 1.5–11.9 s | Refused the xT-by-player question (never set `by="player"`); "first half" as minutes 0–45, missing stoppage time (6 shots, not 7) |

Both models used `compare_metric` and `tournament_metric` correctly on first use (Mexico 9.58 pooled PPDA; Messi 1.57 xT over 7 matches).

**Mixed-model setups were not run.** The owner asked to decide from these results instead (ADR-024). Cost by role is planner about 8%, executor about 75% and composer about 17% on both models.

## 2026-11-29: Whole-agent comparison (8 sample questions, in-process tools)

The same 8 questions as the AGENT.md pilot, run on the full agent with one model for every role. "Correct" means the answer is right on inspection, not just that it passed the verifier.

| Model (`prime:` …) | Correct | Cost for 8 | Time per question | Notes |
|---|---|---|---|---|
| `openai/gpt-oss-120b` (prompts v3) | **8/8** | $0.021 | 1.2–9.8 s | Default |
| `openai/gpt-oss-120b` (prompts v4, rerun) | 6/8 | $0.025 | 1.2–12 s | Same model, different paths: once guessed "Group Stage" for Spain v Morocco, once dropped the minute filter. **Single runs vary; measure rates in Phase 5.** |
| `qwen/qwen3.8-27b` | **8/8** | $0.042 (2×) | 4.8–116 s (mean ~27 s) | Richest answers (adds completion %, context). Too slow for the 15 s chat target: one false-premise question took 7 calls and 53k input tokens |
| `openai/gpt-oss-20b` | 4/8 | $0.013 (0.6×) | 1.0–8.7 s | **Wrong answers that passed the verifier.** It copied the prompt's "Kane scored once, not twice" example into the Mbappé answer; reversed PPDA ("France pressed more… 11.73 vs 9.77"); gave the wrong player for xT; refused the Spain passes question without fetching |
| `deepseek/deepseek-v4.1-flash-1017` | n/a | $0.0008 | n/a | **8/8 `provider_error`:** Prime rate-limited it (429 after retries). Availability is part of model choice |

**Cost by role** (gpt-oss-120b pilot): planner 10%, **executor 71%**, composer 19%. The executor resends the 7 tool schemas and results on each tool round, which makes its traffic input-heavy. Prime served 40k of the 57k input tokens from cache.

**Correction:** on 2026-11-28 I projected DeepSeek Flash at about 3.5× cheaper per eval question than gpt-oss-120b, assuming both use the same token counts. That broke our own rule ("project from that model's own usage"). The probe itself showed DeepSeek using about 2× the input tokens for the same prompts (a different tokenizer and chat template) and about 2× the output. The owner's earlier project found it about 3× **more** expensive per task, with 3.6× the output tokens (hidden reasoning), though more accurate there. Its cost on this agent is unmeasured until Prime stops rate-limiting it.

## 2026-11-28: Prime Inference, hosted models with tool calling

- **Setup:** 12 "Hosted by Prime" models (base tier; `-flex`/`-fast` variants not probed), `temperature=0`, `reasoning_effort=low`, `max_tokens` 2048 per case (512 for `smoke`).
- **Spend:** about $0.0097 measured over ~68 calls in total. Wallet went from $3.1504 to $3.1417 (billing lags).
- **Fixture fixes made during the run** (so the scores below are fair):
  1. `grounded_answer` first used a match ID the history had never looked up, so several models called `list_matches` to check it. That was reasonable behaviour. The history now includes the `list_matches` step.
  2. The tool result said "7 shots" but listed 2 event IDs. DeepSeek noticed and pointed out the mismatch. The fixture now lists 7 IDs.

  The `grounded_answer` column comes from the corrected fixture. The other columns are from the first run.

| Model (`prime:` …) | $/M in / out | smoke | tool_selection | grounded_answer | router (JSON) | parallel (soft) | Hard | Output tokens, 5 cases | Mean latency | Cost, 5 cases |
|---|---|---|---|---|---|---|---|---|---|---|
| `openai/gpt-oss-120b` | 0.35 / 0.75 | ✅ | ✅ | ✅ | ✅ | ➖ one call | 4/4 | 202 | 0.9 s | $0.00062 |
| `openai/gpt-oss-20b` | 0.20 / 0.30 | ✅ | ✅ | ✅ | ✅ | ➖ one call | 4/4 | 227 | 0.7 s | $0.00033 |
| `deepseek/deepseek-v4.1-flash-1017` | 0.044 / 0.70 | ✅ | ✅ | ✅ | ✅ | ✅ | 4/4 | 435 | 1.0 s | $0.00036 |
| `qwen/qwen3.8-27b` | 0.24 / 2.20 | ✅ | ✅ | ✅ | ✅ | ✅ | 4/4 | 532 | 1.6 s | $0.00149 |
| `qwen/qwen3.6-35b-a3b` | 0.12 / 0.90 | ✅ | ✅ | ✅ | ✅ (1,030 tokens for one label) | ✅ | 4/4 | 1,863 | 1.9 s | $0.00193 |
| `thinkingmachines/inkling-2-small` | 0.15 / 0.50 | ✅ | ✅ | ✅ | ✅ | ✅ | 4/4 | 482 | 1.3 s | $0.00045 |
| `nvidia/nemotron-3.5-super-vl` | 0.15 / 0.45 | ✅ | ✅ | ✅ | ✅ | ✅ | 4/4 | 825 | 2.8 s | $0.00056 |
| `ricursiveai/ripple-65b-preview` | 0.10 / 0.30 | ✅ | ✅ | ✅ (v1 ❌, see below) | ✅ | ✅ | 4/4 | 193 | 1.0 s | $0.00017 |
| `google/gemma-4-31b-it` | 0.20 / 0.335 | ✅ | ✅ | ✅ | ✅ | ✅ | 4/4 | 642 | **5.0 s** | $0.00048 |
| `google/gemma-4-26b-a4b-it` | 0.10 / 0.36 | ✅ | ✅ | ✅ (383–866 hidden tokens) | ✅ | ➖ one call | 4/4 | 1,648 | 3.1 s | $0.00076 |
| `thinkingmachines/inkling-2-mini` | 0.06 / 0.24 | ✅ | ✅ | ✅ | ✅ | ➖ one call | 4/4 | 474 | 2.6 s | $0.00021 |
| `qwen/qwen3.5-9b` | 0.085 / 0.125 | ✅ | ✅ | ✅ | ❌ **truncated**: 2,048 hidden tokens, empty answer | ✅ | 3/4 | 2,567 | 3.5 s | $0.00050 |

### What we learned
- **Tool calling and JSON-schema output work on Prime's OpenAI-compatible endpoint** for every model here, and no tool call had invalid JSON. Prime also reports cached prompt tokens (`cache_read` > 0 on repeated system prompts and tools).
- **The hallucination check works.** In the first `grounded_answer` run, `ripple-65b-preview` added "(a 1–1 draw)". That number wasn't in any tool output; it came from the model's own memory. The real verifier must catch exactly this. Once the score was in the tool result (the corrected fixture), the same model passed.
- **Reasoning-token reporting is unreliable.** `qwen3.5-9b` used all 2,048 tokens and reported 0 reasoning tokens. `gemma-4-26b` and `qwen3.6-35b` also spent hundreds of hidden tokens while reporting 0. **Trust `output_tokens` (what is billed), not `reasoning_tokens`.**
- **Token-hungry models are expensive in practice even at low list prices.** `qwen3.6-35b-a3b` wrote 1,030 tokens to produce one JSON label.
- **Agent traffic is input-heavy** (tool definitions plus tool results), so input price matters most. Rough projection for a 300-question eval run at ~3 calls and ~2.5k input / ~300 output tokens per question:
  - `gpt-oss-120b`: about $1.00
  - `deepseek-v4.1-flash`: about $0.29
  - `inkling-2-small`: about $0.42

  The wallet is about $3.14, so this matters.

- **Cross-check with the owner's earlier project (pycode-rl, 2026-11-20 pilot).** There, `qwen3.6-35b-a3b` used about 2.5× DeepSeek's tokens and scored 0.15, mostly because answers were cut off at the token cap rather than because the tasks were hard. A run costed from DeepSeek's usage was heading for $1.3–1.5 and was stopped at 33/80 attempts. This probe shows the same pattern: 1,863 output tokens against DeepSeek's 435 (4.3×). The probe would have caught it for about $0.002.
- **`nvidia/nemotron-3.5-super-vl`:**
  - **Strengths:** It is reliable. It passed every hard case and the parallel-call case, its router answer gave a correct, well-reasoned `out_of_scope`, and it is one of the few models that reports its reasoning tokens honestly.
  - **Weaknesses:** It thinks on everything. About 75% of its output tokens were reasoning, including 27 tokens to say "OK". That makes it 2.8 s per call on average (router 4.6 s), about 3× gpt-oss-120b. With 3–4 calls per question, that strains the 15 s P95 chat target. It is also a bit sloppy: stray `"\n\n"` text next to tool calls, tabs inside the JSON (still valid), and `list_matches(team="Spain")` without the opponent, a valid but broader query than other models made.
  - **Cost:** cheap per call. A 300-question run would cost about $0.45, between DeepSeek and gpt-oss-120b.
  - **Fit:** Its vision ability is unused here (event data, no images).
  - **Verdict:** a reserve candidate, not on the shortlist. Revisit it for a non-interactive role where latency doesn't matter, such as report narratives or as a second-opinion verifier.

### Shortlist for the Phase 5 eval bank
`openai/gpt-oss-120b`, `deepseek/deepseek-v4.1-flash-1017`, `qwen/qwen3.8-27b`, `thinkingmachines/inkling-2-small`. Also worth comparing: one Claude model via the Prime gateway or the Anthropic API, for the README model comparison.
