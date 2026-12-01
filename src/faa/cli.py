"""`faa` command-line entry point. Commands are added as each phase lands."""

from __future__ import annotations

import typer

from faa import __version__
from faa.agent.cli import ask as ask_command
from faa.api.cli import app as api_app
from faa.config import WC2022_COMPETITION_ID, WC2022_EXPECTED_MATCHES, WC2022_SEASON_ID
from faa.evals.cli import app as eval_app
from faa.llm.cli import app as llm_app
from faa.metrics.cli import app as metrics_app
from faa.models.xg.cli import app as xg_app
from faa.models.xt.cli import app as xt_app
from faa.report.cli import report as report_command
from faa.tools.cli import app as tools_app
from faa.viz.cli import app as viz_app

app = typer.Typer(help="Football Analyst Agent (data: StatsBomb).", no_args_is_help=True)
app.add_typer(llm_app, name="llm")
app.command("ask")(ask_command)
app.command("report")(report_command)
app.add_typer(metrics_app, name="metrics")
app.add_typer(xg_app, name="xg")
app.add_typer(xt_app, name="xt")
app.add_typer(tools_app, name="tools")
app.add_typer(viz_app, name="viz")
app.add_typer(eval_app, name="eval")
app.add_typer(api_app, name="api")


@app.callback()
def main() -> None:
    """Football Analyst Agent CLI."""


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.command()
def scope(
    competition: int = typer.Option(WC2022_COMPETITION_ID, help="StatsBomb competition_id"),
    season: int = typer.Option(WC2022_SEASON_ID, help="StatsBomb season_id"),
) -> None:
    """Check match count and 360 coverage for a competition-season (network)."""
    from faa.ingest.catalog import fetch_coverage

    cov = fetch_coverage(competition, season)

    typer.echo(f"competition_id={cov.competition_id} season_id={cov.season_id}")
    typer.echo(f"matches={cov.n_matches} with_360={cov.n_with_360} full_360={cov.full_360}")
    typer.echo(f"dates={cov.first_date}..{cov.last_date}")
    for stage, n in sorted(cov.stages.items(), key=lambda kv: -kv[1]):
        typer.echo(f"  {stage}: {n}")
    if (competition, season) == (WC2022_COMPETITION_ID, WC2022_SEASON_ID) and (
        cov.n_matches != WC2022_EXPECTED_MATCHES or not cov.full_360
    ):
        typer.echo("WARNING: WC 2022 coverage differs from the logged scope decision.", err=True)
        raise typer.Exit(code=1)


@app.command()
def ingest(
    competition: int = typer.Option(WC2022_COMPETITION_ID, help="StatsBomb competition_id"),
    season: int = typer.Option(WC2022_SEASON_ID, help="StatsBomb season_id"),
    match: int | None = typer.Option(None, help="Ingest only this match"),
) -> None:
    """Ingest a competition-season (default WC 2022) into the analyst database."""
    from faa.config import get_settings
    from faa.ingest.pipeline import ingest_competition
    from faa.ingest.source import OpenData
    from faa.ingest.store import Store

    s = get_settings()
    source = OpenData(s.open_data_base_url, cache_dir=s.raw_dir)
    with Store(s.analyst_db_path, s.parquet_dir, memory_limit=s.duckdb_memory_limit) as store:
        report = ingest_competition(
            competition,
            season,
            source=source,
            store=store,
            concurrency=s.ingest_concurrency,
            only_match=match,
            progress=typer.echo,
        )
    typer.echo(
        f"Ingested {report.matches} matches: {report.events} events, {report.lineup_rows} "
        f"lineup rows, {report.frame_rows} 360 rows in {report.seconds:.0f}s -> "
        f"{s.analyst_db_path}"
    )


if __name__ == "__main__":
    app()
