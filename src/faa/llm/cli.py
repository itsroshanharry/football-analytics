"""`faa llm ...` commands: list models, probe models, check the Prime wallet."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import typer

if TYPE_CHECKING:
    from faa.llm.probe import ProbeSummary

app = typer.Typer(help="LLM provider tools (catalogue, probes, wallet).", no_args_is_help=True)


@app.command("models")
def models(
    provider: str = typer.Option("prime", help="Provider with a /models endpoint"),
    hosted_only: bool = typer.Option(True, help="Prime: only models hosted by Prime"),
    tools_only: bool = typer.Option(True, help="Only models that support tool calling"),
    search: str | None = typer.Option(None, help="Substring filter on model id"),
) -> None:
    """List models with prices (USD per million tokens), cheapest output first."""
    from faa.config import get_settings
    from faa.llm.catalog import fetch_catalog

    rows = [
        m
        for m in fetch_catalog(provider, get_settings())
        if (not hosted_only or m.serving in (None, "hosted"))
        and (not tools_only or m.supports_tools)
        and (not search or search.lower() in m.id.lower())
    ]
    rows.sort(key=lambda m: (m.pricing.output_per_mtok if m.pricing else float("inf"), m.id))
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
    """Balance via the `prime` CLI, or None if it isn't installed or logged in."""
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


def _print_summary(s: ProbeSummary) -> None:
    (hp, ht), (sp, st) = s.hard, s.soft
    out_tok = sum(r.usage.output_tokens for r in s.responses)
    rsn_tok = sum(r.usage.reasoning_tokens for r in s.responses)
    lat = f"{s.mean_latency_s:.1f}s" if s.mean_latency_s is not None else "-"
    truncated = sum(r.truncated for r in s.responses)
    typer.echo(
        f"\n{s.spec}: {hp}/{ht} passed (+{sp}/{st} soft) | cost ${s.cost_usd:.5f} | "
        f"out tok {out_tok} (reasoning {rsn_tok}) | mean latency {lat} | truncated {truncated}"
    )
    for r in s.results:
        mark = "PASS" if r.passed else "ERR " if r.error else "soft" if r.case.soft else "FAIL"
        usage = ""
        if r.response is not None:
            u = r.response.usage
            usage = f" [in {u.input_tokens} out {u.output_tokens} rsn {u.reasoning_tokens}]"
        typer.echo(f"  {mark} {r.case.name}{usage} {r.error or '; '.join(r.notes)}")
    if s.aborted:
        typer.echo(f"  aborted: {s.aborted}")


@app.command("probe")
def probe(
    model: list[str] = typer.Argument(..., help="Model specs, e.g. prime:openai/gpt-oss-120b"),
    budget_usd: float | None = typer.Option(
        None, help="Hard cap on measured spend for the whole probe (default FAA_LLM_RUN_BUDGET_USD)"
    ),
    max_tokens: int | None = typer.Option(None, help="Override every case's max_tokens cap"),
    case: list[str] | None = typer.Option(None, help="Run only these case names (repeatable)"),
) -> None:
    """Probe models with 5 small project-shaped requests; log usage, cost and capability."""
    from faa.config import get_settings
    from faa.llm import get_llm_client
    from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient
    from faa.llm.probe import CASES, run_probe

    cases = CASES
    if case:
        if unknown := set(case) - {c.name for c in CASES}:
            raise typer.BadParameter(f"unknown case(s): {sorted(unknown)}")
        cases = [c for c in CASES if c.name in case]
    if max_tokens:
        cases = [replace(c, max_tokens=max_tokens) for c in cases]

    s = get_settings()
    meter = CostMeter(budget_usd if budget_usd is not None else s.llm_run_budget_usd)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    recorder = JsonlRecorder(s.logs_dir / "probes" / f"probe-{stamp}.jsonl")

    bal_before = _prime_balance() if any(m.startswith("prime:") for m in model) else None
    if bal_before is not None:
        typer.echo(f"Prime wallet before: ${bal_before:.4f}")
    typer.echo(f"Budget for this probe: ${meter.budget_usd:.4f}  log: {recorder.path}")

    for spec in model:
        try:
            inner = get_llm_client(spec, settings=s)
        except ValueError as e:
            typer.echo(f"\n{spec}: cannot build client: {e}", err=True)
            continue
        summary = run_probe(MeteredClient(inner, meter, recorder), cases)
        _print_summary(summary)
        if summary.aborted and "budget" in summary.aborted.lower():
            break

    typer.echo(
        f"\nMeasured spend: ${meter.spent_usd:.5f} over {meter.calls} calls "
        f"({meter.unpriced_calls} unpriced)"
    )
    if bal_before is not None and (bal_after := _prime_balance()) is not None:
        typer.echo(f"Prime wallet after: ${bal_after:.4f} (billing posts in batches; may lag)")
