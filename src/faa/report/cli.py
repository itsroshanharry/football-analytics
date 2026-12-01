"""`faa report --match <id>`: build the post-match report as one HTML file."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import typer


def report(
    match: int = typer.Option(..., help="StatsBomb match_id (see `faa tools call list_matches`)"),
    narrative: bool = typer.Option(True, help="Add the LLM summary (verified; one LLM call)"),
    model: str | None = typer.Option(None, help="Summary model (default FAA_LLM_MODEL)"),
    budget_usd: float = typer.Option(0.05, help="Hard cap on the summary's measured spend"),
    out: Path | None = typer.Option(None, help="Output file (default data/reports/<id>.html)"),
) -> None:
    """Build the post-match report: headline stats, chances, pass networks, pressing,
    set pieces, top performers by xT, and a verified summary."""
    from faa.config import get_settings
    from faa.llm import get_app_llm_client
    from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient
    from faa.report.build import build_report
    from faa.report.narrative import write
    from faa.report.render import render_html
    from faa.tools.context import ToolContext, ToolError

    started = time.perf_counter()
    s = get_settings()
    try:
        r = build_report(ToolContext.from_settings(), match)
    except ToolError as e:
        raise typer.BadParameter(str(e)) from e
    if narrative:
        llm = MeteredClient(
            get_app_llm_client(model, settings=s),
            CostMeter(budget_usd),
            JsonlRecorder(s.logs_dir / "reports" / "llm-calls.jsonl"),
        )
        r.narrative = asyncio.run(write(r, llm))
    path = out or s.data_dir / "reports" / f"{match}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(r), encoding="utf-8")
    total = time.perf_counter() - started
    typer.echo(f"Report -> {path}  ({total:.1f} s; sections built in {r.build_seconds:.1f} s)")
    if r.narrative:
        n = r.narrative
        state = "verified" if n.verified else n.note
        typer.echo(f"Summary: {state}; {n.attempts} attempt(s), ${n.cost_usd or 0:.4f}, {n.model}")
