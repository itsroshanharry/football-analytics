"""`faa xg ...` commands: build shot datasets, train and evaluate the xG model."""

from __future__ import annotations

import typer

app = typer.Typer(help="Expected-goals model.", no_args_is_help=True)


@app.command("build-data")
def build_data(
    include_women: bool = typer.Option(True, help="Include women's competitions (for ablation)"),
) -> None:
    """Download shots for the training pool (all competitions except WC 2022) and the
    WC 2022 test set. Resumable: finished competition-seasons are skipped."""
    from faa.config import get_settings
    from faa.ingest.source import OpenData
    from faa.models.xg.dataset import build_test_set, build_training_pool

    s = get_settings()
    xg_dir = s.data_dir / "xg"
    test_path = build_test_set(
        OpenData(s.open_data_base_url, cache_dir=s.raw_dir), xg_dir / "test_shots.parquet"
    )
    typer.echo(f"Test set: {test_path}")
    # The pool is not cached as raw JSON (several GB); shot contexts keep what we need.
    paths = build_training_pool(
        OpenData(s.open_data_base_url),
        xg_dir / "train_shots",
        include_women=include_women,
        concurrency=6,
        progress=typer.echo,
    )
    typer.echo(f"Training pool: {len(paths)} competition-seasons in {xg_dir / 'train_shots'}")
