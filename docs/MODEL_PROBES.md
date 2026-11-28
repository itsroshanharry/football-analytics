# Model probe results

Probes are run with `uv run faa llm probe` (see [LLM_PROVIDERS.md](LLM_PROVIDERS.md)). Raw logs are in `logs/probes/` (git-ignored). Newest run at the top.

---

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
