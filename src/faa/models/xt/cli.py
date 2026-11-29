"""`faa xt ...` commands: build move data and fit the Expected Threat grid."""

from __future__ import annotations

import json

import typer

app = typer.Typer(help="Expected Threat (xT) grid.", no_args_is_help=True)


@app.command("build-data")
def build_data() -> None:
    """Download moves and shots from the xT tournaments (not WC 2022)."""
    from faa.config import get_settings
    from faa.ingest.source import OpenData
    from faa.models.xt.data import build_xt_data

    s = get_settings()
    moves, shots = build_xt_data(
        OpenData(s.open_data_base_url), s.data_dir / "xt", progress=typer.echo
    )
    typer.echo(f"Wrote {moves} and {shots}")


@app.command("fit")
def fit() -> None:
    """Fit the 16 x 12 grid; write artifacts/xt/grid.json and docs/models/xt/."""
    import numpy as np
    import polars as pl

    from faa.config import REPO_ROOT, get_settings
    from faa.models.xt.fit import fit_xt
    from faa.models.xt.report import grid_plot

    s = get_settings()
    moves = pl.read_parquet(s.data_dir / "xt" / "moves.parquet")
    shots = pl.read_parquet(s.data_dir / "xt" / "shots.parquet")
    grid = fit_xt(
        (moves["start_x"].to_numpy(), moves["start_y"].to_numpy()),
        (moves["end_x"].to_numpy(), moves["end_y"].to_numpy()),
        moves["success"].to_numpy(),
        (shots["x"].to_numpy(), shots["y"].to_numpy()),
        shots["goal"].to_numpy(),
    )
    out = REPO_ROOT / "artifacts" / "xt" / "grid.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    meta: dict[str, int] = {
        "matches": moves["match_id"].n_unique(),
        "moves": moves.height,
        "successful_moves": int(moves["success"].sum()),
        "shots": shots.height,
        "goals": int(shots["goal"].sum()),
    }
    out.write_text(json.dumps({**grid.to_dict(), "data": meta}) + "\n", encoding="utf-8")
    docs = REPO_ROOT / "docs" / "models" / "xt"
    grid_plot(grid, docs / "xt_grid.png")
    summary: dict[str, float | int] = {
        **meta,
        "iterations": grid.iterations,
        "max_xt": float(np.max(grid.values)),
        "min_xt": float(np.min(grid.values)),
    }
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    typer.echo(json.dumps(summary, indent=2))
