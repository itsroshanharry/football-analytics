"""The 32 WC 2022 teams: flags and kit colours, for the UI and the report (ADR-031).

Flags are the MIT-licensed flag-icons SVGs bundled in `faa/assets/flags`; kit colours
are approximate shirt colours. `kit_colors` picks colours that stay apart from each
other and from the pitch, so two red teams (Morocco v Portugal) or a green shirt on
grass (Mexico) remain readable.
"""

from __future__ import annotations

import base64
import json
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

GRASS = "#0f4d33"  # the UI's pitch colour (frontend --grass)
TEAM_GAP = 25.0  # min OKLab distance (x100) between the two teams' colours
GRASS_GAP = 12.0  # min OKLab distance (x100) to the pitch (dots also carry a white ring)
KEEPERS = ("#f6d04d", "#c13cff", "#22d3ee", "#ff5fa2")
FALLBACK = {"attack": "#6cabdd", "defend": "#f47230", "keeper": "#f6d04d"}


def _assets() -> Path:
    return Path(str(resources.files("faa") / "assets"))


@lru_cache(maxsize=1)
def teams() -> dict[str, dict[str, Any]]:
    """Team name (as StatsBomb spells it) -> {flag, kit, flag_colors}."""
    data = json.loads((_assets() / "teams.json").read_text(encoding="utf-8"))
    return dict(data["teams"])


def flag_path(code: str) -> Path | None:
    """The SVG for a flag code, or None (codes are checked against the team table, so
    a request can't name any other file)."""
    if code not in {t["flag"] for t in teams().values()}:
        return None
    path = _assets() / "flags" / f"{code}.svg"
    return path if path.is_file() else None


def _oklab(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    lms = (
        0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
        0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
        0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b,
    )
    l_, m_, s_ = (v ** (1 / 3) for v in lms)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def distance(a: str, b: str) -> float:
    """Perceptual distance between two hex colours (OKLab, x100)."""
    pa, pb = _oklab(a), _oklab(b)
    return 100 * float(sum((x - y) ** 2 for x, y in zip(pa, pb, strict=True)) ** 0.5)


def _on_grass(kit: list[str]) -> str:
    return next((c for c in kit if distance(c, GRASS) >= GRASS_GAP), kit[-1])


def kit_colors(attack: str | None, defend: str | None) -> dict[str, str]:
    """Pure: colours for the attacking team, the defending team and the defending
    keeper. The attacking team keeps its home colour if it reads on the pitch; the
    defending team switches to its alternate on a clash; the keeper takes the first
    candidate (yellow, then others) that stands apart from both teams and the pitch."""
    t = teams()
    if attack not in t or defend not in t:
        return dict(FALLBACK)
    a = _on_grass(t[attack]["kit"])
    kit = t[defend]["kit"]
    options = sorted(kit, key=lambda c: distance(c, GRASS) < GRASS_GAP)  # readable first
    # Neither kit clears the gap (Qatar maroon v Croatia's red and navy): white bibs.
    d = next((c for c in [*options, "#ffffff"] if distance(c, a) >= TEAM_GAP), None)
    if d is None:
        d = max(kit, key=lambda c: distance(c, a))

    def gap(c: str) -> float:
        return min(distance(c, a), distance(c, d), distance(c, GRASS))

    keeper = next((c for c in KEEPERS if gap(c) >= TEAM_GAP), max(KEEPERS, key=gap))
    return {"attack": a, "defend": d, "keeper": keeper}


def public_table() -> dict[str, dict[str, Any]]:
    """What the UI needs per team: the flag URL path, kit and flag colours."""
    return {
        name: {"flag": t["flag"], "flag_url": f"/api/flags/{t['flag']}.svg",
               "kit": t["kit"], "flag_colors": t["flag_colors"]}
        for name, t in teams().items()
    }  # fmt: skip


def flag_data_uri(team: str) -> str | None:
    """The team's flag as a data URI, for self-contained HTML (the report)."""
    t = teams().get(team)
    path = flag_path(t["flag"]) if t else None
    if path is None:
        return None
    return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
