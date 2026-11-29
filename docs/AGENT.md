# The analyst agent

`uv run faa ask "question" [--backend mcp|inprocess] [--model <spec>] [--budget-usd 0.10]`

Data: StatsBomb.

## How it works

```
question → planner → executor ⇄ tools → composer → verifier ─ok─→ answer + evidence
               │          (bounded loop)      ▲          │
               └─ out_of_scope / ambiguous ───┘          └─unsupported number→ composer (≤ 2 retries) → fail safe
```

| Node | What it does | Code |
|---|---|---|
| **planner** | Classifies the question (lookup, metric, comparative, multi_step, chart, false_premise, out_of_scope, ambiguous) and drafts 1–4 steps naming tools. Structured output, and it states no numbers. Out-of-scope and ambiguous questions skip the tools. | `graph.py` `Agent.plan`, prompt `prompts/planner.md` |
| **executor** | A tool-calling loop over the seven analyst tools, at most 6 rounds. Tool errors go back to the LLM verbatim, so it fixes its own calls ("Did you mean ['Argentina']?"). If it stops after only discovery calls (`list_matches`, `list_metrics`), it gets **one nudge** to fetch the facts. | `Agent.execute`, `prompts/executor.md` |
| **composer** | Writes the answer from the tool results only, as structured output `{status, answer, key_numbers}`. Statuses: answered, premise_corrected, refused, needs_clarification. | `Agent.compose`, `prompts/composer.md` |
| **verifier** | **Code, not an LLM.** Every number in the answer and `key_numbers` must match a number in the tool results, the question or the fixed product scope (2022, 64 matches), at the answer's precision. Rounding is allowed; arithmetic is not. A tool `minute` also supports minute + 1 (the match clock), ordinals are checked, number words ("twice") are checked, and event UUIDs are ignored. A failure sends the draft back with feedback; after 2 retries the agent fails safe. | `verifier.py` |

**Evidence is attached by code.** For every successful tool call it records the tool, its parameters, the event IDs and the chart references. The LLM never writes evidence, so it can't invent it.

**Tools (ADR-020):**
- **The app** uses an MCP client: `MCPTools` launches `faa tools serve` over stdio.
- **Tests and evals** use `InProcessTools`, which calls the registry directly.
- Both give identical results, which a test checks.

**Cost and safety:**
- Every LLM call goes through `MeteredClient`, with a hard per-command budget, a JSONL log of each call and a concurrency cap.
- Each run is traced to `logs/agent/runs-*.jsonl`, with the question, plan, tool calls, verifier reports, final answer, tokens, cost and latency.

**Prompts** are versioned Markdown files (`prompts/*.md`, with a version header). The current versions are planner v2, executor v4 and composer v4. They use placeholders, not real names, in examples (FINDINGS A7).

**Models per role (ADR-022):** the executor uses `FAA_LLM_MODEL`. The planner and composer can take their own (`FAA_LLM_PLANNER_MODEL`, `FAA_LLM_COMPOSER_MODEL`, or `--planner-model` / `--composer-model`). A model comparison is in [MODEL_PROBES.md](MODEL_PROBES.md).

## Pilot (2026-11-29, `prime:openai/gpt-oss-120b`, MCP backend)

Eight sample questions, one per category, with the final prompts.

| Question | Category → status | Answer (abridged) | Cost | Time |
|---|---|---|---|---|
| Argentina's xG in the final vs France? | multi_step → answered | Argentina 3.11, France 2.23 | $0.0039 | 9.8 s |
| Spain's completed passes in the first 30 min vs Morocco? | metric → answered | 231 (SQL check: 231 of 249) | $0.0032 | 4.0 s |
| Argentina player with most xT from progressive passes in the final? | multi_step → answered | Gonzalo Montiel, 0.12 xT | $0.0035 | 6.4 s |
| Why did Mbappé score four goals in the final? | false_premise → **premise_corrected** | "three, not four", at 80', 81', 118' | $0.0031 | 4.2 s |
| How fast was Messi sprinting in the final? | out_of_scope → **refused** | Speed needs tracking data | $0.0004 | 1.2 s |
| How did we do? | ambiguous → **needs_clarification** | "Which match or team?" | $0.0005 | 1.4 s |
| Show me France's pass network in the final | chart → answered | Chart, 116 passes, minutes 0–40 | $0.0038 | 7.2 s |
| Who pressed more intensely in the final, by PPDA? | metric → answered | Argentina 9.77 vs France 11.73 | $0.0027 | 5.8 s |

**Totals:** all 8 verified on the first attempt, **$0.021** in total (about $0.0026 per question), 1–10 s each. The chat target is P95 < 15 s.

**What the first pilot run caught (fixed before the run above):**
- **The verifier blocked a real hallucination.** For the Mbappé question, the executor had stopped after `list_matches`, and the composer wrote "he scored **two**" from memory. He scored three. With no tool result behind it, the verifier rejected it three times and the agent failed safe rather than answer wrongly. The fix is the executor nudge plus a goals example in its prompt.
- **A clarifying question was rejected** because it mentioned "World Cup **2022**", which no tool had returned. The product scope is now an allowed fact.

**Watch in evals (Phase 5):**
- For "which **Argentina** player…", the executor computed xT for both teams without a team filter. The answer was right because the top player happened to be Argentine.
- Some players have no lineup nickname, so they show by full name ("Dayotchanculle Upamecano").

## Tests (no API calls)

- **`tests/agent/test_graph.py`:** the whole graph with a scripted LLM. Covers:
  - the **verifier blocking an injected wrong number** and then accepting the fix (the Phase 4 "Done when" test);
  - the fail-safe after retries;
  - out-of-scope questions skipping the tools;
  - tool-error recovery and the discovery nudge;
  - scope facts in a clarifying question;
  - the agent over the MCP backend.
- **`tests/agent/test_verifier.py`:** rounding, arithmetic, match-clock minutes, ordinals, number words, UUIDs.
- **`tests/agent/test_tool_backend.py`:** the MCP and in-process backends return identical results.
