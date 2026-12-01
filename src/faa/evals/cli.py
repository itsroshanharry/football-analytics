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

DEFAULT_BANK = "wc2022-v2"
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
    if not costs:  # CI has no logs: use the baseline, this model's own measured run
        return baseline_cost(model, RESULTS_DIR / "baseline.json")
    return statistics.mean(costs), len(costs)


def baseline_cost(model: str, path: Path) -> tuple[float | None, int]:
    """The committed baseline's measured cost per question, if it is for `model`."""
    if not path.exists():
        return None, 0
    base = json.loads(path.read_text(encoding="utf-8"))
    per_q = base.get("cost_per_question_usd")
    if base.get("model") != model or per_q is None:
        return None, 0
    return float(per_q), int(base.get("scored") or 0)


def judge_call_cost(spec: str) -> tuple[float | None, int]:
    """Mean measured cost per call for `spec`, from its own past judge calls and probes."""
    from faa.config import get_settings
    from faa.evals.bank import RESULTS_DIR

    costs: list[float] = []
    paths = [
        *RESULTS_DIR.glob("*.judge-calls.jsonl"),
        *get_settings().logs_dir.glob("probes/*.jsonl"),
    ]
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("event") == "llm_call" and r.get("spec") == spec and r.get("cost_usd"):
                costs.append(float(r["cost_usd"]))
    return (statistics.mean(costs) if costs else None), len(costs)


def run_judge(
    results: Path, questions: list[Any], *, spec: str, budget_usd: float, quality: bool
) -> list[str]:
    """Judge the disputed misses (and, with `quality`, every answered question) that the
    cache doesn't already cover. Returns the ids the judge overturned."""
    from faa.config import get_settings
    from faa.evals.judge import cached_verdicts, disputed
    from faa.evals.run import judge_cache, load_answers, score_run
    from faa.llm import get_llm_client
    from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient

    _, answers = load_answers(results)
    _, scored = score_run(questions, results)
    cached = cached_verdicts(judge_cache(results), answers)
    qs = {q.id: q for q in questions}
    want = [
        i for i in scored
        if (disputed(i) or (quality and i.scored and i.status == "answered"))
        and not (i.id in cached and (cached[i.id].get("quality") or not quality))
    ]  # fmt: skip
    if not want:
        typer.echo("Judge: nothing new to judge.")
        return []
    per_call, _ = judge_call_cost(spec)
    est = f"~${per_call * len(want):.3f}" if per_call else "unknown (no usage yet)"
    typer.echo(f"Judge {spec}: {len(want)} answers, projected {est}; budget ${budget_usd:.2f}")
    if per_call and per_call * len(want) > budget_usd:
        typer.echo("Judge projection exceeds its budget; skipping (raise --judge-budget-usd).")
        return []
    s = get_settings()
    llm = MeteredClient(
        get_llm_client(spec, settings=s),
        CostMeter(budget_usd),
        JsonlRecorder(results.with_suffix(".judge-calls.jsonl")),
        4,
    )
    jobs = [(qs[i.id], answers[i.id]["answer"], quality) for i in want]
    asyncio.run(_judge(jobs, llm, judge_cache(results)))
    typer.echo(f"Judge spent ${llm.meter.spent_usd:.4f}")
    _, rescored = score_run(questions, results)
    return [i.id for i in rescored if i.judged]


async def _judge(jobs: list[Any], llm: Any, cache: Path) -> None:
    from faa.evals.judge import judge_items

    await judge_items(jobs, llm, cache)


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
        "cost_per_question_usd", "judge_overturned", "quality_mean", "not_scored",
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
    only_failed: Path | None = typer.Option(
        None, help="Only the questions this past run got wrong (re-check fixes cheaply)"
    ),
    approved: bool = typer.Option(False, help="Owner approved a run projected above $1"),
    dry_run: bool = typer.Option(False, help="Show the projection and stop"),
    judge: bool = typer.Option(True, help="Let the LLM judge re-check disputed misses"),
    judge_budget_usd: float = typer.Option(0.10, help="Hard cap for the judge"),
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
    if only_failed:
        from faa.evals.run import load_answers

        past_bank = load_answers(only_failed)[0]["bank"]
        _, past = score_run(load_bank(past_bank), only_failed)
        failed = {i.id for i in past if i.scored and not i.correct}
        questions = [q for q in questions if q.id in failed]
        missing = failed - {q.id for q in questions}
        typer.echo(f"Re-running {len(questions)} failed questions from {only_failed.name}")
        if missing:
            typer.echo(f"  not in this bank (resampled): {sorted(missing)}")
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
    if judge:
        run_judge(
            out, questions, spec=s.llm_judge_model, budget_usd=judge_budget_usd, quality=False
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


@app.command("judge")
def judge_command(
    results: Path = typer.Argument(..., help="Results JSONL from `faa eval run`"),
    model: str | None = typer.Option(None, help="Judge model (default FAA_LLM_JUDGE_MODEL)"),
    budget_usd: float = typer.Option(0.10, help="Hard cap on the judge's measured spend"),
    quality: bool = typer.Option(False, help="Also grade every answered question 1-5"),
) -> None:
    """Re-check disputed misses with the LLM judge (cached), then re-score."""
    from faa.config import get_settings
    from faa.evals.bank import load_bank
    from faa.evals.run import load_answers, score_run
    from faa.evals.score import summarize

    header, answers = load_answers(results)
    questions = load_bank(header["bank"])
    spec = model or get_settings().llm_judge_model
    overturned = run_judge(results, questions, spec=spec, budget_usd=budget_usd, quality=quality)
    header, scored = score_run(questions, results)
    summary = summarize(scored)
    path = _write_summary(results, header, summary)
    typer.echo(f"Summary: {path}")
    _print_summary(summary)
    if overturned:
        typer.echo("\nOverturned by the judge (read these):")
        qs = {q.id: q for q in questions}
        for qid in overturned:
            typer.echo(f"  [{qid}] {qs[qid].question}\n    {answers[qid]['answer'].get('answer')}")


@app.command("baseline")
def baseline(results: Path = typer.Argument(..., help="Results JSONL of a full run")) -> None:
    """Record a full run as evals/results/baseline.json (committed): its summary and each
    question's pass/fail, for `faa eval gate` (ADR-034)."""
    from faa.evals.bank import RESULTS_DIR, load_bank
    from faa.evals.gate import FULL_RUN_MIN, baseline_record
    from faa.evals.run import load_answers, score_run
    from faa.evals.score import summarize

    header, _ = load_answers(results)
    header, scored = score_run(load_bank(header["bank"]), results)
    if sum(s.scored for s in scored) < FULL_RUN_MIN:
        raise typer.BadParameter(f"a baseline needs a full run (>= {FULL_RUN_MIN} answers)")
    data = baseline_record(header, scored, summarize(scored))
    data["results_file"] = results.name
    target = RESULTS_DIR / "baseline.json"
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    typer.echo(f"Baseline -> {target} ({len(data['per_question'])} questions)")


@app.command("gate")
def gate(
    results: Path = typer.Argument(..., help="Results JSONL of the candidate run"),
    baseline_path: Path | None = typer.Option(
        None, "--baseline", help="Baseline JSON (default evals/results/baseline.json)"
    ),
) -> None:
    """Pass or fail a candidate run: flips against the baseline and the acceptance
    targets (ADR-034). Exits 1 on failure, for CI. No LLM calls."""
    from faa.evals.bank import RESULTS_DIR, load_bank
    from faa.evals.gate import check
    from faa.evals.run import load_answers, score_run
    from faa.evals.score import summarize

    path = baseline_path or RESULTS_DIR / "baseline.json"
    if not path.exists():
        raise typer.BadParameter(f"no baseline at {path}: run `faa eval baseline` first")
    base = json.loads(path.read_text(encoding="utf-8"))
    header, _ = load_answers(results)
    header, scored = score_run(load_bank(header["bank"]), results)
    report = check(scored, summarize(scored), base)
    kind = "full bank" if report.full else f"subset ({report.compared} compared)"
    typer.echo(f"Eval gate, {kind}, baseline {base.get('git')} ({base.get('model')})")
    for line in report.passes:
        typer.echo(f"  PASS  {line}")
    for line in report.failures:
        typer.echo(f"  FAIL  {line}")
    if report.flips:
        typer.echo("Flipped to wrong: " + ", ".join(report.flips))
    typer.echo("GATE PASSED" if report.ok else "GATE FAILED")
    if not report.ok:
        raise typer.Exit(1)
