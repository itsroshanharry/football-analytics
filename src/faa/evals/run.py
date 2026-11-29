"""Run the agent over a bank (PLAN.md §7.4 runner rules).

- One model, no fallback: an eval measures that model (ADR-025).
- In-process tools (ADR-020), concurrency capped, a hard budget on measured spend.
- Each raw answer is appended to the results JSONL as it arrives, so a stopped run keeps
  its results and can be resumed (`--resume`).
- Provider errors and budget stops are recorded, never scored as wrong answers.
- The final answer is re-verified against re-run tool outputs, to count any number that
  slipped through (the hallucinated-number rate must be 0).
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from faa.agent.graph import SCOPE_FACTS, Agent, load_prompt
from faa.agent.tool_backend import InProcessTools
from faa.agent.verifier import verify
from faa.config import REPO_ROOT, get_settings
from faa.evals.bank import RESULTS_DIR, Question
from faa.evals.score import Scored, score_one
from faa.llm.base import LLMClient
from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient
from faa.llm.types import BudgetExceededError
from faa.tools.context import ToolContext


def prompt_versions() -> dict[str, str]:
    out = {}
    for name in ("planner", "executor", "composer"):
        m = re.search(r"version:\s*(\d+)", load_prompt(name).splitlines()[0])
        out[name] = m.group(1) if m else "?"
    return out


def git_sha() -> str | None:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True
        )
    except OSError:
        return None
    return r.stdout.strip() or None


async def unsupported_in_final(tools: InProcessTools, question: str, answer: dict[str, Any]) -> int:
    """Re-run the answer's tool calls (deterministic) and count final-answer numbers that
    none of them supports. The verifier already blocks these, so this should be 0. Goes
    through the same backend (and its lock) as the agent's own calls."""
    outputs = []
    for e in answer.get("evidence", []):
        r = await tools.call(e["tool"], e["arguments"])
        if r.ok:
            outputs.append(r.data)
    texts = [str(answer.get("answer", ""))] + [
        str(k.get("value", "")) for k in answer.get("key_numbers", [])
    ]
    return len(verify(texts, outputs, question=f"{question} ({SCOPE_FACTS})").unsupported)


def done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {
        r["id"]
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and "id" in (r := json.loads(line)) and r.get("event") == "answer"
        and not str(r["answer"].get("status", "")).startswith(("provider_error", "budget"))
    }  # fmt: skip


def default_out(bank: str, model: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return RESULTS_DIR / f"{bank}-{re.sub(r'[^A-Za-z0-9.-]+', '_', model)}-{stamp}.jsonl"


async def run_bank(
    questions: Sequence[Question],
    *,
    bank: str,
    model: str,
    llm: LLMClient,
    budget_usd: float,
    out: Path,
    concurrency: int = 8,
    ctx: ToolContext | None = None,
) -> Path:
    """Answer every question not already in `out`; append raw records as they arrive."""
    s = get_settings()
    ctx = ctx or ToolContext.from_settings()
    tools = InProcessTools(ctx)
    meter = CostMeter(budget_usd)
    out.parent.mkdir(parents=True, exist_ok=True)
    calls = JsonlRecorder(out.with_suffix(".llm-calls.jsonl"))
    metered = MeteredClient(llm, meter, calls, concurrency)
    results = JsonlRecorder(out)
    skip = done_ids(out)
    results.write(
        {
            "event": "run_start",
            "bank": bank,
            "model": model,
            "prompts": prompt_versions(),
            "git": git_sha(),
            "budget_usd": budget_usd,
            "resumed_skipping": len(skip),
            "max_tokens": s.llm_max_tokens,
            "temperature": s.llm_temperature,
            "effort": s.llm_effort,
        }
    )
    slots = asyncio.Semaphore(concurrency)
    stopped = False

    async def one(q: Question) -> None:
        nonlocal stopped
        async with slots:
            if stopped:
                answer: dict[str, Any] = {"status": "budget_exhausted", "answer": ""}
            else:
                try:
                    answer = (await Agent(metered, tools).ask(q.question)).as_dict()
                except BudgetExceededError as e:
                    stopped = True
                    answer = {"status": "budget_exhausted", "answer": str(e)}
            unsupported = (
                await unsupported_in_final(tools, q.question, answer)
                if answer.get("evidence")
                else 0
            )
            results.write(
                {"event": "answer", "id": q.id, "answer": answer, "unsupported_final": unsupported}
            )

    await asyncio.gather(*(one(q) for q in questions if q.id not in skip))
    results.write(
        {"event": "run_end", "spent_usd": round(meter.spent_usd, 6), "calls": meter.calls}
    )
    return out


def load_answers(path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """(run_start header, id -> latest answer record) from a results JSONL."""
    header: dict[str, Any] = {}
    answers: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("event") == "run_start" and not header:
            header = r
        elif r.get("event") == "answer":
            answers[r["id"]] = r  # a resumed run's later record wins
    return header, answers


def score_run(questions: Sequence[Question], path: Path) -> tuple[dict[str, Any], list[Scored]]:
    """Score a results file with the code scorer, then apply any cached judge verdicts
    (no LLM calls here)."""
    from faa.evals.judge import apply_verdicts, cached_verdicts

    header, answers = load_answers(path)
    scored = [
        score_one(q, answers[q.id]["answer"], answers[q.id].get("unsupported_final", 0))
        for q in questions
        if q.id in answers
    ]
    apply_verdicts(scored, cached_verdicts(judge_cache(path), answers))
    return header, scored


def judge_cache(results: Path) -> Path:
    return results.with_suffix(".judge.jsonl")
