"""`faa metrics ...` commands."""

from __future__ import annotations

import json

import typer

app = typer.Typer(help="Metrics and derived tables.", no_args_is_help=True)


@app.command("build")
def build() -> None:
    """Rebuild the derived tables `possessions` and `passes_enriched` (needs the xT grid)."""
    from faa.config import REPO_ROOT, get_settings
    from faa.db import AnalystDB
    from faa.ingest.store import Store
    from faa.metrics.derived import passes_enriched
    from faa.metrics.possessions import build_possessions
    from faa.models.xt.fit import XTGrid

    s = get_settings()
    grid_path = REPO_ROOT / "artifacts" / "xt" / "grid.json"
    if not grid_path.exists():
        raise typer.BadParameter("xT grid missing: run `uv run faa xt fit` first")
    grid = XTGrid.from_dict(json.loads(grid_path.read_text(encoding="utf-8")))
    with AnalystDB(s.analyst_db_path) as db:
        events = db.events()
    pos, passes = build_possessions(events), passes_enriched(events, grid)
    with Store(s.analyst_db_path, s.parquet_dir, memory_limit=s.duckdb_memory_limit) as store:
        store.replace_table("possessions", pos)
        store.replace_table("passes_enriched", passes)
    typer.echo(f"possessions: {pos.height} rows; passes_enriched: {passes.height} rows")
