# LLM providers: configuration, cost safety and probing

The LLM layer (`src/faa/llm`) is provider-agnostic. Agent, report and eval code depend only on the `LLMClient` protocol. A model is chosen by a **spec string**, `"<provider>:<model id>"`, so switching model or provider is a config change, not a code change.

## Choosing a model

Set the spec in `.env` (see `.env.example`):

```
FAA_LLM_MODEL=prime:openai/gpt-6-luna      # the agent (ADR-024)
FAA_LLM_EVAL_MODEL=prime:openai/gpt-6-luna # CI eval subset
FAA_LLM_FALLBACK_MODELS=prime:openai/gpt-oss-120b,prime:google/gemini-2.5-flash  # app only (ADR-025)
```

| Provider | Spec example | Adapter | Key env var | Notes |
|---|---|---|---|---|
| `prime` | `prime:openai/gpt-oss-120b` | OpenAI-compatible | `PRIME_API_KEY` | Prime Intellect Inference, `https://api.pinference.ai/api/v1`. Live prices from `/models`. Optional `PRIME_TEAM_ID` for team accounts. |
| `anthropic` | `anthropic:claude-opus-5-5` | Native Anthropic SDK | `ANTHROPIC_API_KEY` | Server-side refusal fallback on. `temperature` is not sent (current Claude models reject it). |
| `openai` | `openai:gpt-5-mini` | OpenAI-compatible | `OPENAI_API_KEY` | Uses `max_completion_tokens`. |
| `groq` | `groq:<model>` | OpenAI-compatible | `GROQ_API_KEY` | |
| `custom` | `custom:<model>` | OpenAI-compatible | `CUSTOM_LLM_API_KEY` + `CUSTOM_LLM_BASE_URL` | Azure OpenAI's v1 API (`https://<resource>.openai.azure.com/openai/v1/`, model = deployment name), vLLM, a LiteLLM proxy, OpenRouter, and so on. |

Prime's gateway also lists Claude, GPT and Gemini models (e.g. `prime:anthropic/claude-sonnet-5.5`), billed to the Prime wallet. Gateway models can be listed but unserved or rate-limited (DeepSeek v4.1 Flash was, on two days), so probe them first and keep a Prime-hosted fallback.

**Fallback (app only).** `faa ask` wraps each role's model in `FallbackClient` (`faa.llm.fallback`). On a provider failure that another model might not share (429, 404, 408, 409, 5xx, network), it moves to the next model in `FAA_LLM_FALLBACK_MODELS` and stays there for 5 minutes before trying the primary again. Bad requests and bad keys (400/401/403) are raised, not retried elsewhere. Each logged call records the model that answered. Probes and evals never fall back, because they measure one model.

Add a new OpenAI-compatible provider with one entry in `faa.llm.providers.PROVIDERS` and one settings field for its key.

## Code layout (`src/faa/llm`)

| Module | Holds |
|---|---|
| `types.py` | Neutral messages, tool specs (with `validate_args`), requests, responses, usage, errors |
| `base.py` | The `LLMClient` protocol, plus `BaseClient`: defaults, timing, SDK error mapping and cost, shared by both adapters (sync and async) |
| `openai_compat.py` | Chat Completions translators (Prime, OpenAI, Groq, custom) |
| `anthropic_client.py` | Messages API translators (native, for thinking-block replay and refusal fallback) |
| `providers.py` | Registry, `provider:model` specs, endpoint resolution |
| `pricing.py`, `catalog.py` | Prices and cost; live `/models` catalogue and price lookup |
| `metered.py` | `MeteredClient`: budget check, measured cost, JSONL call log, concurrency cap. Wraps any client |
| `probe/` | Probe fixtures, cases with their graders, runner |
| `cli.py` | `faa llm models / probe / wallet` |

Use the base client for one-off calls. Wrap it in `MeteredClient` for any batch (probes, evals, reports).

## Cost-safety rules (enforced in code)

These are the rules from the owner's Prime Inference notes, with where each one is enforced.

| # | Rule | Where |
|---|---|---|
| 1 | **Probe every new model first** with a few tiny calls and read its real token use before running many calls. | `uv run faa llm probe <spec>` (below). Standing rule in `CLAUDE.md`. |
| 2 | **Always cap `max_tokens`.** | `GenerationDefaults.max_tokens` (`FAA_LLM_MAX_TOKENS`, default 4096). A call can lower it but never leave it unbounded. |
| 3 | **Cap concurrency** at about 8. | `MeteredClient(max_concurrency=...)` caps concurrent `acomplete` calls (`FAA_LLM_MAX_CONCURRENCY`). |
| 4 | **Report truncation.** A low cap can make a strong model look bad. | `LLMResponse.truncated` (`finish_reason == "length"`). Probes flag it, and evals must not score a truncated answer as a normal one. |
| 5 | **Cost comes from measured usage**, using the model's own `usage` × its own price. | `ModelPricing.cost(usage)` → `LLMResponse.cost_usd`. Prime prices are fetched live from `/models`. |
| 6 | **Save each result as it arrives** (append-only JSONL). | `MeteredClient` appends every call and provider error to JSONL through `JsonlRecorder`. |
| 7 | **Errors are not answers.** Retry 429/5xx with backoff, and record provider errors apart from model mistakes. | SDK retries (`FAA_LLM_MAX_RETRIES`, default 4). Failures after that raise `LLMProviderError`. Invalid tool-call JSON is a *model* mistake (`ToolCall.parse_error`). |
| 8 | **Set `temperature` explicitly.** | `FAA_LLM_TEMPERATURE` (default 0.0) is always sent to OpenAI-compatible providers. |
| 9 | **Budget per run.** | `MeteredClient` checks its `CostMeter` before every call and stops a probe, eval or report batch once measured spend reaches `FAA_LLM_RUN_BUDGET_USD` (default $0.50). |
| 9a | **Ask the owner before any run projected above $1.** Project the cost from *that model's own* probe usage, never from another model's. | Standing rule in `CLAUDE.md`. The Phase 5 eval runner prints a projection and stops for confirmation above $1. Lesson from the owner's earlier project: a run of `qwen3.6-35b-a3b` was costed from DeepSeek's token use, used about 2.5× more tokens, and was heading for $1.3–1.5 before it was stopped at 33/80. |
| 10 | **Check the wallet** before and after large jobs. Billing posts in batches and can lag by a few cents. | `uv run faa llm wallet`. `faa llm probe` prints the balance before and after. |
| 11 | **Windows:** if a CLI crashes printing symbols, set `PYTHONUTF8=1`. | Documented in `CLAUDE.md`. |

Refusals and truncations are **returned, not raised**, so their cost is still counted.

## Probing a model

```bash
uv run faa llm models                       # Prime-hosted models with tool calling, with prices
uv run faa llm probe prime:openai/gpt-oss-120b prime:qwen/qwen3.8-27b --budget-usd 0.05
uv run faa llm probe <spec> --case grounded_answer   # re-run one case
```

The probe sends five short requests shaped like this project's work, and scores each one with code (no LLM judge):

| Case | Checks | Hard/soft |
|---|---|---|
| `smoke` | The endpoint serves the model. Measures baseline token and reasoning overhead. | hard |
| `tool_selection` | Picks a tool with schema-valid arguments and states no numbers itself. | hard |
| `grounded_answer` | Given a realistic tool history, answers only from tool output. Any number not in a tool result counts as a hallucination (a mini verifier). | hard |
| `router_out_of_scope` | Returns schema-valid JSON and routes a tracking-data question ("how fast was X sprinting") to `out_of_scope`. | hard |
| `parallel_tools` | Issues both calls of a comparison in one turn. This affects latency, not correctness. | soft |

Every response is appended to `logs/probes/probe-<timestamp>.jsonl` (git-ignored). Results and the model choice are recorded in [MODEL_PROBES.md](MODEL_PROBES.md) and `DECISIONS.md`.

A probe is a **screen, not a selection**. It rules out models that can't do the basics or that burn tokens. The final choice comes from the Phase 5 eval bank.
