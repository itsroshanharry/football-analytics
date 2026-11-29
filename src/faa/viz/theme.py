"""One visual style for every chart (validated palette; see docs/METRICS.md § Charts).

Colours come from the dataviz reference palette and were checked with its validator:
- team slots 1-2 (blue, orange) pass CVD and normal-vision separation on white;
- routine slots 1-3 (blue, orange, aqua) pass all-pairs (scatter-safe). Anything past
  three folds into "Other" grey.
Orange and aqua sit below 3:1 contrast on white, so every chart ships direct labels
or a legend, plus its data as a table (`ChartResult.data`).
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from matplotlib.figure import Figure

SURFACE = "#ffffff"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
PITCH_LINES = "#c7c7c7"
OTHER = "#9c9c9c"

TEAM_COLORS = ("#257de0", "#f47230")  # slot 1 blue, slot 2 orange
CATEGORY_COLORS = ("#257de0", "#f47230", "#00b894")  # all-pairs-safe first three
SEQUENTIAL_BLUES = (
    "#cce3fd",
    "#9dc8f7",
    "#6aabf1",
    "#338ced",
    "#2370cd",
    "#1757ac",
    "#0e3d7e",
)

FIGSIZE = (10, 7)
DPI = 150


@dataclass(frozen=True)
class ChartResult:
    """A rendered chart plus the exact data drawn, so the verifier and evals can check
    the chart, and the UI can redraw it interactively (CLAUDE.md rule 2)."""

    chart: str
    title: str
    png: bytes
    data: dict[str, Any]
    event_ids: list[str] = field(default_factory=list)
    filters: dict[str, Any] = field(default_factory=dict)

    def as_dict(self, include_png: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "chart": self.chart,
            "title": self.title,
            "data": self.data,
            "event_ids": self.event_ids,
            "filters": self.filters,
        }
        if include_png:
            out["png_bytes"] = len(self.png)
        return out


def setup() -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "figure.facecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "text.color": TEXT_PRIMARY,
            "axes.labelcolor": TEXT_SECONDARY,
            "xtick.color": TEXT_SECONDARY,
            "ytick.color": TEXT_SECONDARY,
            "axes.edgecolor": PITCH_LINES,
            "font.size": 10,
            "axes.titlesize": 13,
            "legend.frameon": False,
        }
    )


def pitch(**kwargs: Any) -> Any:
    from mplsoccer import Pitch

    return Pitch(
        pitch_type="statsbomb",
        pitch_color=SURFACE,
        line_color=PITCH_LINES,
        linewidth=1,
        line_zorder=1,
        **kwargs,
    )


def finish(fig: Figure, title: str) -> bytes:
    """Title, StatsBomb attribution, PNG bytes; closes the figure."""
    import matplotlib.pyplot as plt

    from faa.attribution import add_attribution

    fig.suptitle(title, color=TEXT_PRIMARY, fontsize=13, x=0.02, ha="left")
    add_attribution(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=DPI, facecolor=SURFACE)
    plt.close(fig)
    return buf.getvalue()


def display_names(events: Any) -> dict[str, str]:
    """Full StatsBomb name -> common name (lineup nickname when there is one)."""
    if "player_nickname" not in events.columns:
        return {}
    pairs = events.select("player", "player_nickname").drop_nulls().unique()
    return dict(pairs.iter_rows())


def short_name(player: str | None, names: dict[str, str]) -> str:
    return names.get(player or "", player or "")
