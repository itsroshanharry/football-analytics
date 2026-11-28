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


@app.command("train")
def train(
    rebuild_features: bool = typer.Option(False, help="Recompute cached feature tables"),
) -> None:
    """Train the baseline, main model and ablations; evaluate on WC 2022 (held out)."""
    from faa.config import REPO_ROOT, get_settings
    from faa.models.xg.report import run_all

    s = get_settings()
    xg_dir = s.data_dir / "xg"
    report = run_all(
        sorted((xg_dir / "train_shots").glob("*.parquet")),
        xg_dir / "test_shots.parquet",
        cache_dir=xg_dir,
        artifacts_dir=REPO_ROOT / "artifacts" / "xg",
        docs_dir=REPO_ROOT / "docs" / "models" / "xg",
        rebuild_features=rebuild_features,
        progress=typer.echo,
    )
    typer.echo(f"\n{'model':<28} {'logloss':>8} {'brier':>7} {'auc':>6} {'ece':>6} {'xG':>7} goals")
    for name, r in report["results"].items():
        t = r["test"]
        typer.echo(
            f"{name:<28} {t['log_loss']:>8.4f} {t['brier']:>7.4f} {t['roc_auc']:>6.3f} "
            f"{t['ece']:>6.3f} {t['xg_total']:>7.1f} {t['goals']}"
        )


@app.command("score")
def score_wc2022() -> None:
    """Write WC 2022 shots with our xG and StatsBomb xG to `shots_enriched`."""
    import polars as pl

    from faa.config import REPO_ROOT, get_settings
    from faa.ingest.store import Store
    from faa.models.xg.report import score_shots_table

    s = get_settings()
    table = score_shots_table(
        REPO_ROOT / "artifacts" / "xg" / "xgboost_main.joblib",
        pl.read_parquet(s.data_dir / "xg" / "test_features.parquet"),
    )
    with Store(s.analyst_db_path, s.parquet_dir, memory_limit=s.duckdb_memory_limit) as store:
        n = store.replace_frame("shots_enriched", table, {"competition_id": 43, "season_id": 106})
    typer.echo(f"shots_enriched: {n} shots, our xG total {table['xg'].sum():.1f}")
