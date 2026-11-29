"""`faa viz ...` commands: render the standard chart set for a match."""

from __future__ import annotations

import json
import re
from pathlib import Path

import typer

app = typer.Typer(help="Charts.", no_args_is_help=True)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@app.command("render")
def render(
    match: int = typer.Option(3869685, help="Match id (default: the WC 2022 final)"),
    out: Path | None = typer.Option(None, help="Output folder (default docs/images/<match>)"),
) -> None:
    """Render all six charts for a match as PNGs (images only: the per-event chart data
    is not written, so nothing resembling raw StatsBomb data lands in the repo)."""
    from faa.config import REPO_ROOT, get_settings
    from faa.db import AnalystDB
    from faa.metrics.core import EventFilter
    from faa.models.xt.fit import XTGrid
    from faa.viz import charts

    s = get_settings()
    grid = XTGrid.from_dict(
        json.loads((REPO_ROOT / "artifacts" / "xt" / "grid.json").read_text(encoding="utf-8"))
    )
    with AnalystDB(s.analyst_db_path) as db:
        m, events = db.match(match), db.events(match)
    home, away = m["home_team"], m["away_team"]
    folder = out or REPO_ROOT / "docs" / "images" / _slug(f"wc2022 {m['stage']} {home} {away}")
    folder.mkdir(parents=True, exist_ok=True)
    f = EventFilter(match_id=match)
    rendered = {
        "shot_map": charts.shot_map(events, f),
        "xg_timeline": charts.xg_timeline(events, f),
        f"pass_network_{_slug(home)}": charts.pass_network_chart(
            events, EventFilter(match_id=match, team=home)
        ),
        f"pressure_heatmap_{_slug(away)}": charts.pressure_heatmap(
            events, EventFilter(match_id=match, team=away)
        ),
        "xt_moves": charts.xt_pass_map(events, f, grid),
        "corners": charts.set_piece_map(events, f, kind="corner"),
    }
    for name, chart in rendered.items():
        (folder / f"{name}.png").write_bytes(chart.png)
        typer.echo(f"{folder / name}.png  ({chart.title})")
