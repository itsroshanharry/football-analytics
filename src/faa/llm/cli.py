"""`faa llm ...` commands: list models, probe models, check the Prime wallet."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import UTC, datetime

import typer

app = typer.Typer(help="LLM provider tools (catalogue, probes, wallet).", no_args_is_help=True)


@app.command("models")
def models(
    provider: str = typer.Option("prime", help="Provider with a /models endpoint"),
    hosted_only: bool = typer.Option(True, help="Prime: only models hosted by Prime"),
    tools_only: bool = typer.Option(True, help="Only models that support tool calling"),
    search: str | None = typer.Option(None, help="Substring filter on model id"),
) -> None:
    """List models with prices (USD per million tokens)."""
    from faa.config import get_settings
    from faa.llm.catalog import fetch_catalog

    rows = fetch_catalog(provider, get_settings())
    if hosted_only:
        rows = [m for m in rows if m.serving in (None, "hosted")]
    if tools_only:
        rows = [m for m in rows if m.supports_tools]
    if search:
        rows = [m for m in rows if search.lower() in m.id.lower()]
    rows.sort(key=lambda m: (m.pricing.output_per_mtok if m.pricing else 1e9, m.id))
    typer.echo(f"{'model':<44} {'in $/M':>7} {'out $/M':>8} {'ctx':>9} json reason")
    for m in rows:
        p_in = f"{m.pricing.input_per_mtok:.3f}" if m.pricing else "?"
        p_out = f"{m.pricing.output_per_mtok:.3f}" if m.pricing else "?"
        typer.echo(
            f"{m.id:<44} {p_in:>7} {p_out:>8} {m.context_window or '?':>9} "
            f"{'y' if m.supports_json else '-':>4} {'y' if m.supports_reasoning else '-':>6}"
        )
    typer.echo(f"{len(rows)} models")


def _prime_balance() -> float | None:
    exe = shutil.which("prime")
    if not exe:
        return None
    env = {**os.environ, "PYTHONUTF8": "1", "PRIME_DISABLE_VERSION_CHECK": "1"}
    try:
        out = subprocess.run(
            [exe, "wallet", "--output", "json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=60,
            check=True,
        ).stdout
        return float(json.loads(out)["balance_usd"])
    except (subprocess.SubprocessError, ValueError, KeyError):
        return None


@app.command("wallet")
def wallet() -> None:
    """Show the Prime wallet balance (needs the `prime` CLI, logged in)."""
    bal = _prime_balance()
    if bal is None:
        typer.echo(
            "Could not read the Prime wallet (is `prime` installed and logged in?)", err=True
        )
        raise typer.Exit(1)
    typer.echo(f"Prime wallet balance: ${bal:.4f}")


@app.command("probe")
def probe(
    model: list[str] = typer.Argument(..., help="Model specs, e.g. prime:openai/gpt-oss-120b"),
    budget_usd: float | None = typer.Option(
        None, help="Hard cap on measured spend for the whole probe (default FAA_LLM_RUN_BUDGET_USD)"
    ),
    max_tokens: int | None = typer.Option(None, help="Override every case's max_tokens cap"),
    case: list[str] | None = typer.Option(None, help="Run only these case names (repeatable)"),
) -> None:
    """Probe models with 5 tiny project-shaped requests; log usage, cost and capability."""
    from dataclasses import replace

    from faa.config import get_settings
    from faa.llm import get_llm_client
    from faa.llm.probe import build_cases, run_probe
    from faa.llm.runlog import CostMeter, JsonlRecorder

    s = get_settings()
    meter = CostMeter(budget_usd if budget_usd is not None else s.llm_run_budget_usd)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    recorder = JsonlRecorder(s.logs_dir / "probes" / f"probe-{stamp}.jsonl")
    cases = build_cases()
    if case:
        unknown = set(case) - {c.name for c in cases}
        if unknown:
            raise typer.BadParameter(f"unknown case(s): {sorted(unknown)}")
        cases = [c for c in cases if c.name in case]
    if max_tokens:
        cases = [replace(c, max_tokens=max_tokens) for c in cases]

    bal_before = _prime_balance() if any(m.startswith("prime:") for m in model) else None
    if bal_before is not None:
        typer.echo(f"Prime wallet before: ${bal_before:.4f}")
    typer.echo(f"Budget for this probe: ${meter.budget_usd:.4f}  log: {recorder.path}")

    for spec in model:
        try:
            client = get_llm_client(spec, settings=s)
        except (ValueError, KeyError) as e:
            typer.echo(f"\n{spec}: cannot build client: {e}", err=True)
            continue
        summary = run_probe(client, spec, meter=meter, recorder=recorder, cases=cases)
        lat = f"{summary.mean_latency_s:.1f}s" if summary.mean_latency_s is not None else "-"
        typer.echo(
            f"\n{spec}: {summary.passed}/{summary.hard_total} passed"
            f" (+{summary.soft_passed}/{summary.soft_total} soft) | cost ${summary.cost_usd:.5f} | "
            f"out tok {summary.total_output_tokens} (reasoning {summary.total_reasoning_tokens}) | "
            f"mean latency {lat} | truncated {summary.truncations} | errors {summary.errors}"
        )
        for r in summary.results:
            mark = "PASS" if r.passed else ("ERR " if r.error else ("soft" if r.soft else "FAIL"))
            detail = r.error or "; ".join(r.notes)
            usage = ""
            if r.response is not None:
                u = r.response.usage
                usage = f" [in {u.input_tokens} out {u.output_tokens} rsn {u.reasoning_tokens}]"
            typer.echo(f"  {mark} {r.case}{usage} {detail}")
        if summary.aborted:
            typer.echo(f"  aborted: {summary.aborted}")
            if "budget" in summary.aborted.lower():
                break

    typer.echo(
        f"\nMeasured spend: ${meter.spent_usd:.5f} over {meter.calls} calls "
        f"({meter.unpriced_calls} unpriced)"
    )
    if bal_before is not None:
        bal_after = _prime_balance()
        if bal_after is not None:
            typer.echo(f"Prime wallet after: ${bal_after:.4f} (billing posts in batches; may lag)")
