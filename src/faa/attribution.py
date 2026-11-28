"""StatsBomb attribution, required on every chart, report, UI view and the README.

StatsBomb Public Data User Agreement §1.4 and the open-data README: state the data
source as StatsBomb and use the StatsBomb logo from its Media Pack. See
docs/DECISIONS.md (ADR-003).
"""

from __future__ import annotations

import base64
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from matplotlib.figure import Figure

ATTRIBUTION_TEXT = "Data: StatsBomb"
LOGO_FILENAME = "statsbomb_logo.png"
# Gid used to find attribution artists on a figure (tests, idempotency).
ATTRIBUTION_GID = "faa-statsbomb-attribution"

Corner = Literal["bottom-right", "bottom-left"]


def logo_path() -> Path:
    """Path to the bundled StatsBomb Media Pack logo (colour, positive)."""
    path = Path(str(resources.files("faa") / "assets" / LOGO_FILENAME))
    if not path.is_file():
        raise FileNotFoundError(f"StatsBomb logo missing at {path}")
    return path


@lru_cache(maxsize=1)
def logo_data_uri() -> str:
    """Logo as a base64 PNG data URI, for self-contained HTML reports."""
    encoded = base64.b64encode(logo_path().read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def add_attribution(
    fig: Figure,
    *,
    corner: Corner = "bottom-right",
    logo_width_frac: float = 0.14,
    fontsize: float = 8.0,
    text_color: str = "#555555",
) -> Figure:
    """Stamp "Data: StatsBomb" and the StatsBomb logo onto a matplotlib figure.

    Idempotent: calling it twice on the same figure leaves one attribution.
    Returns the same figure for chaining.
    """
    import matplotlib.image as mpimg

    # Remove any previous attribution so the call is idempotent.
    for ax in [a for a in fig.axes if a.get_gid() == ATTRIBUTION_GID]:
        ax.remove()
    for txt in [t for t in fig.texts if t.get_gid() == ATTRIBUTION_GID]:
        txt.remove()

    img = mpimg.imread(str(logo_path()))
    img_h, img_w = img.shape[0], img.shape[1]
    fig_w, fig_h = fig.get_size_inches()
    # Keep the logo's aspect ratio in figure-fraction units.
    logo_h_frac = logo_width_frac * (img_h / img_w) * (fig_w / fig_h)

    margin = 0.01
    if corner == "bottom-right":
        logo_x = 1.0 - margin - logo_width_frac
        text_x, ha = logo_x - margin, "right"
    else:
        logo_x = margin
        text_x, ha = margin + logo_width_frac + margin, "left"

    logo_ax = fig.add_axes((logo_x, margin, logo_width_frac, logo_h_frac))
    logo_ax.imshow(img)
    logo_ax.set_axis_off()
    logo_ax.set_gid(ATTRIBUTION_GID)

    fig.text(
        text_x,
        margin + logo_h_frac / 2,
        ATTRIBUTION_TEXT,
        ha=ha,
        va="center",
        fontsize=fontsize,
        color=text_color,
        gid=ATTRIBUTION_GID,
    )
    return fig


def html_attribution(*, logo_height_px: int = 20) -> str:
    """HTML footer snippet (text + inline logo) for reports and the UI."""
    return (
        '<div class="sb-attribution" style="display:flex;align-items:center;gap:8px;'
        'font-size:12px;color:#555">'
        f"<span>{ATTRIBUTION_TEXT}</span>"
        f'<img src="{logo_data_uri()}" alt="StatsBomb logo" height="{logo_height_px}">'
        "</div>"
    )
