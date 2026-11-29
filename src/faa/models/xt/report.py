"""Heatmap of the fitted xT grid (with StatsBomb attribution)."""

from __future__ import annotations

from pathlib import Path

from faa.models.xt.fit import XTGrid


def grid_plot(grid: XTGrid, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mplsoccer import Pitch

    from faa.attribution import add_attribution

    pitch = Pitch(pitch_type="statsbomb", line_zorder=2)
    fig, ax = pitch.draw(figsize=(10, 7))
    mesh = ax.imshow(
        grid.values,
        extent=(0, 120, 80, 0),
        cmap="Reds",
        alpha=0.85,
        aspect="auto",
        zorder=1,
    )
    fig.colorbar(mesh, ax=ax, shrink=0.7, label="xT (probability of scoring within the possession)")
    ax.set_title("Expected Threat grid (16 x 12), attacking left to right")
    fig.subplots_adjust(bottom=0.12)
    add_attribution(fig)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
