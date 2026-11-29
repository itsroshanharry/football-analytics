"""`faa eval ...`: build banks, run the agent over them, score and set the baseline."""

from __future__ import annotations

import asyncio
import json
import statistics
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer

app = typer.Typer(help="Eval harness (PLAN.md section 7).", no_args_is_help=True)

DEFAULT_BANK = "wc2022-v1"
APPROVAL_USD = 1.0  # CLAUDE.md: ask the owner before any run projected above $1


@app.command("build")
def build(
    name: str = typer.Option(DEFAULT_BANK, help="Bank name (file evals/banks/<name>.jsonl)"),
    seed: int = typer.Option(2022, help="Sampling seed"),
) -> None:
    """Generate a bank from the WC 2022 database. No LLM calls."""
    from faa.evals.bank import save_bank
    from faa.evals.generate import generate
    from faa.evals.run import git_sha
    from faa.tools.context import ToolContext

    questions = generate(ToolContext.from_settings(), seed=seed)
    counts = Counter(q.category for q in questions)
    meta = {
        "name": name,
        "seed": seed,
        "questions": len(questions),
        "by_category": dict(sorted(counts.items())),
        "handwritten": sum(q.source == "handwritten" for q in questions),
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git_sha(),
        "data": "StatsBomb open data, FIFA World Cup 2022 (aggregate answers only)",
    }
    path = save_bank(name, questions, meta)
    typer.echo(f"{len(questions)} questions -> {path}")
    for cat, n in sorted(counts.items()):
        typer.echo(f"  {cat:<14} {n}")


def projected_cost(model: str) -> tuple[float | None, int]:
    """Mean measured cost per question for `model` in every role, from its own past agent
    runs (logs/agent traces and eval results). Never from another model's usage."""
    from faa.config import get_settings
    from faa.evals.bank import RESULTS_DIR

    costs: list[float] = []
    for path in [*get_settings().logs_dir.glob("agent/**/runs*.jsonl")]:
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            roles = set((r.get("models") or {}).values())
            if roles == {model} and r.get("cost_usd") is not None:
                costs.append(float(r["cost_usd"]))
    for path in RESULTS_DIR.glob("*.jsonl"):
        if path.name.endswith(".llm-calls.jsonl"):
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines or json.loads(lines[0]).get("model") != model:
            continue
        for line in lines[1:]:
            r = json.loads(line)
            if r.get("event") == "answer" and r["answer"].get("cost_usd") is not None:
                costs.append(float(r["answer"]["cost_usd"]))
    return (statistics.mean(costs) if costs else None), len(costs)


def _write_summary(path: Path, header: dict[str, Any], summary: dict[str, Any]) -> Path:
    out = path.with_suffix(".summary.json")
    out.write_text(
        json.dumps({"run": header, "summary": summary}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return out


def _print_summary(summary: dict[str, Any]) -> None:
    keys = [
        "questions", "scored", "accuracy", "numeric_accuracy", "hallucinated_number_rate",
        "refusal_accuracy", "premise_correction_rate", "clarification_rate", "chart_correctness",
        "tool_call_accuracy", "evidence_coverage", "unverified_fail_safe", "truncated_calls",
        "latency_p50_s", "latency_p95_s", "latency_p95_non_chart_s", "cost_total_usd",
        "cost_per_question_usd", "not_scored",
    ]  # fmt: skip
    for k in keys:
        typer.echo(f"  {k:<26} {summary.get(k)}")
    typer.echo("  by category:")
    for cat, v in summary["by_category"].items():
        typer.echo(f"    {cat:<14} {v['accuracy']}  (n={v['n']})")


@app.command("run")
def run(
    bank: str = typer.Option(DEFAULT_BANK, help="Bank name or path"),
    subset: int | None = typer.Option(None, help="Stratified subset of about N questions"),
    model: str | None = typer.Option(None, help="Model spec (default FAA_LLM_EVAL_MODEL)"),
    budget_usd: float | None = typer.Option(None, help="Hard cap on measured spend"),
    concurrency: int | None = typer.Option(None, help="Questions in flight (default 8)"),
    resume: Path | None = typer.Option(None, help="Results JSONL to continue"),
    approved: bool = typer.Option(False, help="Owner approved a run projected above $1"),
    dry_run: bool = typer.Option(False, help="Show the projection and stop"),
) -> None:
    """Run the agent over a bank (one model, no fallback), then score it."""
    from faa.config import get_settings
    from faa.evals.bank import load_bank
    from faa.evals.bank import subset as take
    from faa.evals.run import default_out, run_bank, score_run
    from faa.evals.score import summarize
    from faa.llm import get_llm_client
    from faa.llm.cli import _prime_balance

    s = get_settings()
    spec = model or s.llm_eval_model
    questions = take(load_bank(bank), subset)
    budget = budget_usd if budget_usd is not None else s.llm_run_budget_usd
    per_q, n = projected_cost(spec)
    typer.echo(f"{len(questions)} questions on {spec}; budget ${budget:.2f}")
    if per_q is None:
        typer.echo("No measured usage for this model yet: run a small subset first (--subset 8).")
        if subset is None or subset > 12:
            raise typer.Exit(code=1)
    else:
        projected = per_q * len(questions)
        typer.echo(f"Projected ${projected:.3f} (${per_q:.4f}/question from {n} past answers)")
        if projected > budget:
            typer.echo("Projection exceeds the budget; raise --budget-usd or use --subset.")
            raise typer.Exit(code=1)
        if projected > APPROVAL_USD and not approved:
            typer.echo("Projected above $1: get the owner's OK, then pass --approved.")
            raise typer.Exit(code=1)
    if dry_run:
        return
    if spec.startswith("prime:") and (bal := _prime_balance()) is not None:
        typer.echo(f"Prime wallet before: ${bal:.4f}")
    name = Path(bank).stem
    out = resume or default_out(name, spec)
    asyncio.run(
        run_bank(
            questions,
            bank=name,
            model=spec,
            llm=get_llm_client(spec, settings=s),
            budget_usd=budget,
            out=out,
            concurrency=concurrency or s.llm_max_concurrency,
        )
    )
    header, scored = score_run(questions, out)
    summary = summarize(scored)
    path = _write_summary(out, header, summary)
    if spec.startswith("prime:") and (bal := _prime_balance()) is not None:
        typer.echo(f"Prime wallet after: ${bal:.4f} (billing may lag)")
    typer.echo(f"Results: {out}\nSummary: {path}")
    _print_summary(summary)


@app.command("score")
def score(
    results: Path = typer.Argument(..., help="Results JSONL from `faa eval run`"),
    bank: str | None = typer.Option(None, help="Bank (default: the one the run used)"),
    show_wrong: bool = typer.Option(False, help="Print each wrong answer"),
) -> None:
    """Re-score a past run with the current scoring code. No LLM calls."""
    from faa.evals.bank import load_bank
    from faa.evals.run import load_answers, score_run
    from faa.evals.score import summarize

    header, answers = load_answers(results)
    questions = load_bank(bank or header["bank"])
    header, scored = score_run(questions, results)
    summary = summarize(scored)
    path = _write_summary(results, header, summary)
    typer.echo(f"Summary: {path}")
    _print_summary(summary)
    if show_wrong:
        qs = {q.id: q for q in questions}
        for item in scored:
            if item.scored and not item.correct:
                a = answers[item.id]["answer"]
                failed = [k for k, ok in item.checks.items() if not ok]
                typer.echo(f"\n[{item.id}] {qs[item.id].question}\n  failed: {failed}")
                typer.echo(f"  status: {item.status}; answer: {str(a.get('answer', ''))[:300]}")


@app.command("baseline")
def baseline(results: Path = typer.Argument(..., help="Scored results JSONL")) -> None:
    """Record a run's summary as evals/results/baseline.json (committed)."""
    from faa.evals.bank import RESULTS_DIR

    summary_path = results.with_suffix(".summary.json")
    if not summary_path.exists():
        raise typer.BadParameter("score the run first: faa eval score <results>")
    target = RESULTS_DIR / "baseline.json"
    data = json.loads(summary_path.read_text(encoding="utf-8"))
    data["results_file"] = results.name
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    typer.echo(f"Baseline -> {target}")
