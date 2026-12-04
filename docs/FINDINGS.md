# Findings log

Everything we have learned so far, in one place: the data, the models, the LLMs and the process. Each entry gives the evidence and links to the full record. Decisions taken because of a finding live in [DECISIONS.md](DECISIONS.md). Newest sections are added at the bottom.

Data: StatsBomb.

---

## 1. StatsBomb open data (Phase 0–1, 2026-11-28)

| # | Finding | Evidence | Where |
|---|---|---|---|
| D1 | The repository moved from `statsbomb/open-data` to `hudl/open-data`. The old URL redirects. | `competitions.json` and the README fetched from both | ADR-003, ADR-011 |
| D2 | WC 2022 is complete: 64 matches, all with 360 data, 2022-11-20 to 2022-12-18. | `uv run faa scope` | ADR-001 |
| D3 | **Every location is in the acting team's frame,** attacking towards x = 120 in every period. There is no half-time flip to undo. Defensive events sit in the defender's own half. | Shots have x ≥ 89 in periods 1–4; goalkeeper events x ≈ 1–11; clearances median x ≈ 13 | DATA_DICTIONARY.md |
| D4 | **Shot freeze-frames exist for every non-penalty shot, in every competition back to 1974.** 360 data is separate and covers only recent tournaments (236 men's matches outside WC 2022). | Checked PL 2015/16, La Liga 2004/05, WC 2018, WWC 2019, WC 1974; 99% of pool shots have one | ADR-012 |
| D5 | Penalty shootouts are recorded as period 5. Match scores exclude them (the final is 3–3). | WC 2022 final events and matches | ADR-012 |
| D6 | Goals counted from events (`Shot` + `Goal`, plus `Own Goal For`, periods 1–4) **equal the official score in all 64 WC 2022 matches**: 172 goals. | Reconciliation query after ingest | DATA_DICTIONARY.md |
| D7 | **An upstream file is corrupt:** `three-sixty/3845506.json` (Women's Euro 2022) contains NUL bytes partway through and never parses. Every download is byte-identical. | Failed at the same byte (2,637,824) on repeated downloads | dataset.py, DATA_DICTIONARY.md |
| D8 | A dropped connection can return HTTP 200 with a truncated body. A download only counts once it parses. | First pool build stopped at 76/79 | `ingest/source.py` |
| D9 | **The open data is broad but uneven.** 79 competition-seasons, but many are a single match: 18 Champions League finals, and the 1958–1990 World Cups at 1–6 matches each. Some La Liga seasons cover Barcelona's matches only. The four full 2015/16 leagues (PL, La Liga, Serie A, Ligue 1) give 38,772 of the 65,125 men's shots. Pre-2000 data is 35 matches and 1,204 shots (~2%). | Pool statistics | MODEL_CARD.md |
| D11 | **StatsBomb possessions absorb quick win-backs.** A new possession starts only once the other team establishes control, so a ball lost and regained within seconds usually stays one possession. Possession-based counter-press or turnover counts badly undercount. | Possession-based counter-press regains: 1/33 and 1/45 in the final; event-based: 51/159 and 41/168 (24–34% across 3 matches) |
| D12 | StatsBomb `player` is the full legal name ("Lionel Andrés Messi Cuccittini", "Kylian Mbappé Lottin"). The common name is in `lineups.nickname` (null when it equals the full name). | First chart labels read "Cuccittini" and "Lottin" |
| D13 | StatsBomb `minute` is elapsed minutes (a goal at 22:15 has minute 22). Official reports use the match clock (23'). | WC 2022 final goal minutes: data 22/35/79/80/107/117, official 23/36/80/81/108/118 |
| D14 | StatsBomb outcome strings must match exactly. It's "Saved to Post" (lower-case "to"), and the first `shots_on_target` used "Saved To Post", missing 3 WC 2022 shots. Validate constants against `SELECT DISTINCT` on the real data. | Distinct shot outcomes: Off T 448, Blocked 379, Saved 346, Goal 195, Wayward 85, Post 36, Saved to Post 3, Saved Off Target 2 |
| D10 | WC 2022 scale: 234,637 events, 1,494 shots (41 in shootouts), 3.08M player positions in 360 frames. Full ingest takes 76 s (51 s from cache). | `uv run faa ingest` | DATA_DICTIONARY.md |

## 2. xG model (Phase 1, 2026-11-28)

Test set: all 1,453 WC 2022 shots (169 goals), never used for training or tuning. Full numbers: [models/xg/metrics.json](models/xg/metrics.json) and [models/xg/MODEL_CARD.md](models/xg/MODEL_CARD.md).

| # | Finding | Evidence |
|---|---|---|
| X1 | **Our XGBoost xG is on par with StatsBomb's xG**, with a slightly better point estimate that is not significant at 95%. | Log loss 0.2641 vs 0.2715; Brier 0.0761 vs 0.0781; AUC 0.840 vs 0.830. Match-bootstrap 95% CI on the log-loss gap: [−0.0143, +0.0001] |
| X2 | XGBoost beats the logistic-regression baseline significantly. | 0.2641 vs 0.2745; CI [−0.0182, −0.0029] |
| X3 | **Freeze-frame features (keeper and defender positions) are the biggest single gain.** | Removing them: 0.2729 (+0.009). They help the logistic model too (0.2745 → 0.2689) |
| X4 | Adding women's competitions (+29k shots) doesn't help on a men's tournament. | 0.2647 vs 0.2641 |
| X5 | **Older seasons have no detectable effect, positive or negative.** Dropping them scores like dropping the same number of random matches. | Pre-2010: 0.2659 vs random twins 0.2652 ± 0.0007. Pre-2000: 0.2649 vs 0.2641 ± 0.0018. Both bootstrap CIs against the main model include 0 |
| X5a | **How the X5 check works:** (1) **Era cut:** remove every old match and train. Before 2010 that removes 221 of 2,587 men's matches; before 2000, 35. (2) **Random cut:** remove the *same number* of matches, picked at random from any season, and train. (3) Repeat the random cut **5 times** with different random picks, to see the normal range. If the era cut lands inside the random range, old matches are not special: losing them is like losing any matches. | Pre-2010 random cuts: 0.2648, 0.2641, 0.2656, 0.2660, 0.2654 (mean 0.2652); era cut 0.2659 sits among them. `size_matched_controls` in `models/xg/train.py` |
| X6 | Training only on matches with 360 data is worse, because too little data is left. | 4.8k shots → 0.2750 |
| X7 | No overfitting, and the model generalises to the tournament. | Validation log loss (other competitions) 0.2642 ≈ test 0.2641 |
| X8 | **All models are well calibrated.** StatsBomb's xG under-predicts on WC 2022 in the 0.1–0.25 range. Both models' totals are below the 169 goals: ours 161.9, StatsBomb's 155.9. | Calibration plot; ECE 0.013 (ours), 0.017 (StatsBomb) |
| X9 | Training is deterministic and cheap: 7 models plus 10 controls in about 60 s on CPU. | Retrain reproduced identical metrics |
| X11 | **xT must exclude set pieces.** Valuing every move made a Griezmann corner kick the final's top threat move (+0.150), because delivering a set piece into the box looks like a huge jump. Like the original xT, fitting and valuation are open play only. | Final, before and after the fix |
| X12 | The open-play xT grid peaks at 0.254 (central six-yard area) and is about 0.002 in a team's own half. 250 matches give 416k moves; value iteration converges in 81 iterations. | `faa xt fit` summary |
| X10 | Differences under about 0.007 log loss are within noise on a 1,453-shot test set. Claims must use the bootstrap, not point estimates. | Bootstrap CI widths |

**Interview-safe wording:** "Trained and calibrated an XGBoost xG model on about 65k shots from other competitions. It performs on par with StatsBomb's commercial xG on the held-out 2022 World Cup (log loss 0.264 vs 0.272; the bootstrap CI includes zero). Ablations showed that keeper and defender positions drive the gain. Size-matched controls showed no era effect from older seasons."

## 3. LLMs on Prime Inference (Phase 0, 2026-11-28)

Full table: [MODEL_PROBES.md](MODEL_PROBES.md).

| # | Finding | Evidence |
|---|---|---|
| L1 | Prime's OpenAI-compatible endpoint supports tool calling and JSON-schema output for all 12 hosted models probed. No tool call came back with invalid JSON. | 5-case probe, about $0.01 in total |
| L2 | **Reported reasoning-token counts can't be trusted. Use billed `output_tokens`.** | `qwen3.5-9b` used all 2,048 tokens and reported 0 reasoning tokens; gemma-26b and qwen3.6-35b similar |
| L3 | Token-hungry models are expensive in practice despite low list prices. | `qwen3.6-35b-a3b`: 1,030 tokens for one JSON label; 4.3× DeepSeek's output tokens |
| L4 | **The no-invented-numbers check catches real hallucinations.** `ripple-65b` added "(a 1–1 draw)" from memory. The score was correct but did not come from a tool. | `grounded_answer` probe |
| L5 | Probe fixtures must be fair and internally consistent. A missing lookup step and a 7-shot result listing 2 event IDs both caused false failures. DeepSeek correctly flagged the inconsistent provenance. | Probe reruns |
| L6 | Agent traffic is input-heavy (tool definitions and results), so input price dominates. ~~DeepSeek v4.1 flash is about 3.5× cheaper per eval question than gpt-oss-120b.~~ Corrected: that projection assumed equal token counts; see A10 and A14 for measured per-answer cost. | Projected 300-question run: ~$0.29 vs ~$1.00 (superseded) |
| L7 | Whether models honour `reasoning_effort` is **not yet verified**. It is sent on every call. | Open item: low-vs-high probe |
| L8 | From the owner's earlier pycode-rl pilot: a run costed from DeepSeek's usage used 2.5× more tokens on `qwen3.6-35b-a3b` and was stopped at 33/80, heading for $1.3–1.5. Its 0.15 score came from truncation, not task difficulty. Our probe reproduced the token gap for about $0.002. | NOTES.md (pycode-rl); this probe |

## 3b. The agent, live (Phase 4, 2026-11-29)

| # | Finding | Evidence |
|---|---|---|
| A1 | **The verifier caught a real hallucination.** Asked "Why did Mbappé score four goals in the final?", the composer wrote "he scored **two**" from memory (it was three) after the executor fetched only the match ID. With no tool behind the number, the verifier blocked it three times and the agent refused rather than answer wrongly. | First pilot trace; AGENT.md |
| A2 | **gpt-oss-120b can stop tool use too early,** after `list_matches`. One nudge ("now fetch the facts") fixed it. Questions must be checked for missing filters too: "which Argentina player…" was computed without a team filter. | Pilot traces |
| A3 | Constants the product states (WC 2022, 64 matches) must be allowed numbers, or harmless clarifying questions fail verification. | First pilot: "How did we do?" failed safe |
| A4 | **Cost and latency are well inside targets.** About 8–11k input tokens per factual question across 5–6 LLM calls, $0.0026–0.0039 per question, 4–10 s. Refusals and clarifications cost about $0.0005 in about 1.3 s. A 300-question eval at this mix is projected at about $1 on gpt-oss-120b. | 8-question pilot: $0.021 |
| A5 | Mbappé has 4 goal events in the final: 3 in play plus a shootout penalty (period 5). The tools exclude shootouts, so the agent's "three" is right. A naive SQL count says 4. | SQL check |

| A6 | **The verifier checks that a number exists, not that it belongs to the claim.** gpt-oss-20b passed it with "Messi… 0.18 xT from 120 progressive passes" (120 is the pitch length, present in tool outputs), a reversed PPDA reading, and the prompt's own "Kane scored once" example. Phase 5's ground-truth evals must catch these. A claim-level check, where each key number cites its tool-result path, is the next verifier upgrade. | Multi-model pilot |
| A7 | **Never put real names in prompt examples.** A small model copies them into answers. Prompts now use placeholders. | gpt-oss-20b: "Kane scored once, not twice" for a Mbappé question |
| A8 | **The same model and prompt take different paths between runs** (temperature 0 notwithstanding): gpt-oss-120b went 8/8, then 6/8 on the same questions. Model and prompt decisions need eval *rates*, not single runs. | Two gpt-oss-120b pilots |
| A9 | **Cost by role:** executor 71%, composer 19%, planner 10%. A cheaper planner can save at most about 10%. Executor input tokens (tool schemas resent each round) are the real lever. | Per-role split of the pilot |
| A10 | **Per-token price is not cost per answer.** qwen3.8-27b is correct but costs 2× and is about 3× slower; gpt-oss-20b is 0.6× but half wrong; DeepSeek was unavailable. | Multi-model pilot |

| A11 | **Claim-level checks catch what existence checks can't.** Replaying 96 previously verified answers through verifier v2 rejected 3: two reversed-PPDA answers ("France pressed more… 11.73 vs 9.77") and one false alarm (a goal minute written after "against Argentina"), which led to exempting minutes from attribution. | `replay_verifier.py` over all agent logs |
| A12 | **Give models the reading, not just the number.** Tools now return `leader` (highest, lowest, `most_intense_press`), and `compare_metric` / `tournament_metric` return differences and pooled rankings. Both models answered the new cross-match and before/after questions correctly on first use. | 12-question validation |
| A13 | **"Did the press drop?" is ambiguous.** Pressures rose after the 60th minute of the final (90 → 104; 135 → 144 per 90), while France's PPDA also rose (11.08 → 12.65, a less intense press). Both models picked pressure counts. A good answer gives both; evals should accept either with the metric named. `compare_metric` now adds `per_90` and a caution when windows differ by more than 10%. | Final, France, 0–60 vs 60+ |
| A14 | **Cheapest is not weakest.** gpt-6-luna ($0.10 / $0.50 per M) matched or beat models costing 3–8× more per answer: 8/8, then 12/12 on the improved system, at about $0.002 per question. Per-answer cost, measured on the whole agent, is what counts (A10). | Whole-agent screen |
| A15 | **"First half" means `period=1`, not minutes 0–45.** gpt-oss-120b used 0–45 and missed a first-half stoppage-time shot (6 instead of 7). | Morocco vs Portugal |

| A16 | **The first eval run's misses were mostly ours, not the model's.** Of 30 wrong answers out of 356: 17 were the verifier failing safe on correct drafts ("Round of 16" read as an invented 16; "Belgium's PPDA against Croatia was 21.39" attributed to Croatia; "fell by 7.95" when the tool said −7.95; a scoreline "3–0" split between teams; "which two teams?" in a clarification); 9 were a tool gap (the match summary had no goal scorers, so the agent refused or guessed); 4 were bank ambiguity (Croatia and Morocco met twice; "out-press" without a metric). Each now has a fix and a regression test. | Eval run 1, `wc2022-v1`, gpt-6-luna |
| A17 | **The verifier checks numbers, not names.** With no scorers in the tool output, the agent named Ivan Perišić as Croatia's scorer against Brazil (it was Bruno Petković) and the verifier passed it. Fixed at the source (the summary now lists goals and scorers); a name check against tool outputs is a candidate verifier upgrade. | Eval run 1 |
| A18 | **A bank must be deterministic to be versioned.** A `GROUP BY` without `ORDER BY` changed which false-premise questions were sampled between builds. Queries are now ordered and candidate lists sorted; two builds are byte-identical. | Bank v1 vs v2 diff |
| A19 | **Latency under eval concurrency is not chat latency.** Tool calls ran on the event loop, so a 5 s tournament ranking stalled all 8 questions in flight (P95 21.5 s). Tools now run in a worker thread, one at a time. Chat latency should be measured at concurrency 1. | Eval run 1 |

| A20 | **Re-checking only the failures is cheap and enough between baselines.** After the fixes, run 1's 29 failures cost $0.05 to re-run: 28 passed. A free offline replay of the new verifier over the 339 previously accepted answers found 0 new rejections, which covers the regression side. The last miss was another attribution false alarm: a name *after* a number ("21.33 after it against Portugal") now owns it only when joined by "for" or "by". | Run 2; replays |

| A21 | **A one-character effect bug crashed the UI with no console error in production.** `useEffect(() => el?.scrollIntoView(...))` returned a value, React tried to call it as a cleanup ("destroy is not a function"), and the production build only showed "Application error". It was found by adding an error boundary that prints the message, then reproducing on a dev server with its own build folder (`NEXT_DIST_DIR`; a dev server sharing `.next` broke the running build). | UI end-to-end check |

| A22 | **One DuckDB connection can't serve FastAPI's thread pool.** Two sync endpoints at once (the UI loads matches and moments together) raised "connection is busy with another call". The read endpoints now take turns on a lock; a regression test fires 18 requests in parallel. | UI load, first try |
| A23 | **Windows doesn't draw flag emoji, and kit colours clash.** Chrome and Edge on Windows render 🇦🇷 as the letters "AR", so flags are bundled SVGs. Of the 992 team pairings, home kits alone would clash in many (two reds: Morocco v Portugal; maroon v red: Qatar v Croatia), and some home kits vanish on the pitch (Mexico's green, OKLab distance 9.8 from the grass). A tested colour rule picks alternates; France's navy lines needed a light halo to read. | UI flags, headless screenshots |
| A24 | **Pre-warming the cache found two verifier false alarms and one vague example.** 2 of 11 warm-up answers were withheld although every number was in the tool outputs: "1,085" was read as 1 and 085, and the 90 in "per-90" as a claim. Fixed and tested; replaying the verifier over all 321 verified answers from stored eval runs rejected none. Separately, the start-screen chip "Which team pressed most intensely across the whole World Cup?" made the agent rank raw pressures; the eval bank's wording adds "by PPDA", so the chip now does too. | Warm-up log replayed offline (no LLM); `test_false_alarms_from_the_cache_warm_up` |
| A25 | **Clarifying questions were dead ends, and "who" questions about players had no tool.** Each chat message reached the agent alone, so "player" (a reply to "player, team or single shot?") got another clarifying question; the owner had to retype the whole question. Asked in full, the agent found Messi's 6.74 xG but rightly said it couldn't confirm he led, since only teams were ranked. The guardrails behaved; the product didn't. Replies now carry their clarification thread, and the tools rank players (ADR-036). | Owner's test on the live site, 2026-12-04 |

## 4. Process and environment

| # | Finding | What we do now |
|---|---|---|
| P1 | Probe every LLM cheaply before real use. Project costs only from that model's own probe usage. | `faa llm probe`; ask before any run above $1 (CLAUDE.md, ADR-009) |
| P2 | Training numbers need a fair control before they become claims (see X5). | Size-matched controls and match bootstrap in `faa xg train` |
| P3 | On Windows, `uv add` fails while a `faa` command is running, because `faa.exe` is locked. | Install packages before or after long jobs |
| P4 | Windows CLIs can crash printing symbols. | Set `PYTHONUTF8=1` |
| P5 | Real StatsBomb files must never be committed, including as test fixtures. | Tests use invented fixtures (`tests/fixtures.py`) |
| P7 | A scripted find-and-replace that matches nothing fails silently, for example after the formatter has re-wrapped the line. The shot-map legend fix "applied" but changed nothing. | Edit scripts must require exactly one match; check the result (re-render the chart) |
| P8 | Hand-computed fixture expectations can be wrong too. PPDA was first expected as 1.0, but the fixture's throw-in pass also counts, giving 1.5. | When a hand-computed test fails, re-derive by hand before touching the code |
| P9 | **`mcp` 2.x is a breaking major version.** `FastMCP` became `MCPServer`, the low-level `Server` takes `on_list_tools`/`on_call_tool` callbacks instead of decorators, types use snake_case fields (`input_schema`, `structured_content`, `is_error`), and `mcp.Client(server)` connects in-process for tests. | Read the installed package before writing code; see ADR-019 |
| P10 | **DuckDB 2.x refuses a new query while a result is still open.** `execute(...).fetchone()` leaves the result unfinished, and the next query raises `ResourceInUseException`. | Use `fetchall()`, or `con.sql(...)` → Arrow |
| P11 | Test fixtures must look like real matches. A fixture team with no events disappeared from per-team results, and fixture event IDs repeated across matches, which broke an ID join. Real matches always have both teams' Starting XI, and StatsBomb IDs are UUIDs. | `tests/tools/conftest.py` `ToolSource` |
| P12 | **Oracle Cloud: three surprises.** (1) Signup can fail with a generic "error occurred while creating your account" after the card is verified; the third attempt (Chrome, no blockers, name exactly as on the card) succeeded, and each attempt left a ₹100 verification hold. (2) The Always Free A1 allowance is now 1,500 OCPU-hours and 9,000 GB-hours a month, i.e. 2 OCPUs and 12 GB, half the older 4/24 figure. (3) The Ubuntu image's own iptables rejects all but SSH, so opening ports in the security list is not enough. | DEPLOY.md server notes; size the VM at exactly 2/12 |
| P13 | **₹1 domain offers need a 3-year term** (paid upfront, about ₹3,000 for a .com) and renew at 2–3× the price; UPI checkout also asks for an autopay mandate (₹5,400) that can be revoked in the UPI app. A ₹99 one-year .online was the cheap stand-in. | Check the term and renewal; turn off auto-renew and revoke the mandate |
| P14 | **An eval needs the same trained models as production, not just the same code.** On GitHub's runners the data was rebuilt from StatsBomb and xG retrained (about 10 minutes); the agent then answered 6 "what was X's xG?" questions correctly for the CI model, but those values differ slightly from the production model the bank was built with, so all 6 "flipped". The gate did its job (it flagged a real difference); the difference was in the data, not the agent. | The gate runs locally, against production's data; the CI workflow is manual only (ADR-034) |
| P6 | Pre-commit hooks can fix files during a failed commit, and the fix then rides along with the next commit. | Re-stage and check `git show --stat` before pushing |

---

## 5. For the final README (Phase 8): plain-language explanations to include

These explanations came up while reviewing the project. They make the README readable for non-ML readers (coaches, analysts, recruiters).

- **Train / validation / test, as a student and an exam.**
  - **Training shots (85% of pool matches)** are the textbook exercises the model learns from.
  - **Validation (15% of pool matches)** is practice papers. They are never studied from, only used to check progress during training.
  - **WC 2022** is the final exam, sat once at the end.

  Checking on the textbook hides memorising, and checking on the final exam would be cheating. The split is by *match*, so shots from one game never sit on both sides.
- **Boosting and early stopping, as a line of tutors.** XGBoost adds one small decision tree per iteration. Each one is a tutor who fixes the mistakes the earlier ones left. After each tutor the practice score is checked. Up to 3,000 were allowed, with the rule "stop if 100 in a row bring no improvement". The best point was **tree 462**, and the model was rolled back to it. Too few tutors and the student hasn't learned enough; too many and it memorises textbook quirks (overfitting).
- **Why XGBoost beats logistic regression here.** Trees learn combinations, such as "close range AND keeper out of position AND not a header". Logistic regression only adds up separate effects.
- **Metrics in one line each:**
  - **Log loss:** how surprised the model was by what happened; it punishes confident mistakes heavily.
  - **Brier:** mean squared error of the probabilities; capped at 1 per shot.
  - **AUC:** the chance a random goal got a higher xG than a random miss.
  - **Calibration:** when it says 20%, do 20% go in?
  - **ECE:** the average miss from the calibration diagonal.
- **Confidence intervals by bootstrap.** Re-score both models on 1,000 random re-samples of the matches. If the 95% range of the gap includes zero, say "on par", not "better".
- **Ablations and size-matched controls.** Remove one ingredient and retrain to see what it was worth. For "does old data hurt?", compare the era cut with cutting the same number of random matches, five times. If the two look alike, the effect is less data, not old football.
- **Why it's cheap.** About 65k shots × 30 features is a few MB of numbers. Seven models plus ten controls train in about a minute on a laptop CPU, with no GPU or cloud. LLMs are kept for language (understanding questions, choosing tools, explaining). Every number comes from tested code and models like this one.
- **Storage.** Parquet is compressed, columnar, typed table files, one per match per table. DuckDB is an in-file SQL database ("SQLite for analytics"), loaded from them.
- **Gallery.** `uv run faa viz render [--match <id>]` regenerates the six charts into `docs/images/<match>/`. The README already shows the 2022 final. Only the PNGs are committed (published analysis with the StatsBomb logo), never the per-event data behind them (licence §1.2.1).
- **ADRs.** Short dated decision records (what was decided, why, what was rejected) in DECISIONS.md.
