"""Chart builders. Each one returns a ChartResult: PNG + the exact data drawn.

The data comes from the metric functions, so a chart can never disagree with the
numbers the agent states. Coordinates: StatsBomb 120 x 80, each team attacking left
to right in its own frame; on two-team pitches the second team is mirrored
(x' = 120 - x, y' = 80 - y) to attack right to left.
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import polars as pl

from faa.metrics import basic, passing, set_pieces, xt
from faa.metrics.core import EventFilter, apply_filter, enrich, ids, teams_of
from faa.models.xt.fit import XTGrid
from faa.viz import theme
from faa.viz.theme import ChartResult


def clock_minute(elapsed: int) -> int:
    """Match-clock minute for labels: StatsBomb's `minute` is elapsed minutes, so a goal
    at 22:15 has minute 22 and is reported as 23' (the football convention)."""
    return elapsed + 1


def _team_color(teams: list[str], team: str) -> str:
    return theme.TEAM_COLORS[teams.index(team) % len(theme.TEAM_COLORS)]


def _legend_dot(ax: Any, color: str, label: str, *, filled: bool = True) -> None:
    """A fixed-size legend entry (marks on the chart are sized by data)."""
    ax.scatter(
        [],
        [],
        s=70,
        label=label,
        linewidths=1.6,
        edgecolors=color,
        facecolors=color if filled else "none",
    )


def shot_map(events: pl.DataFrame, f: EventFilter, *, source: str = "model") -> ChartResult:
    """Shots on one pitch, sized by xG. Goals are filled and other shots hollow, so the
    outcome is not shown by colour alone."""
    theme.setup()
    teams, names = teams_of(events), theme.display_names(events)
    col = "xg" if source == "model" else "statsbomb_xg"
    totals = basic.xg(events, f, source=source).values
    shots = enrich(apply_filter(events, f)).filter(pl.col("type") == "Shot")
    rows: list[dict[str, Any]] = []
    for r in shots.iter_rows(named=True):
        mirrored = teams.index(r["team"]) == 1 and not f.team
        x, y = r["location_x"], r["location_y"]
        rows.append(
            {
                "event_id": r["id"],
                "team": r["team"],
                "player": theme.short_name(r["player"], names),
                "minute": r["minute"],
                "x": x,
                "y": y,
                "plot_x": 120 - x if mirrored else x,
                "plot_y": 80 - y if mirrored else y,
                "xg": round(float(r[col] or 0), 4),
                "outcome": r["outcome"],
            }
        )
    p = theme.pitch()
    fig, ax = p.draw(figsize=theme.FIGSIZE, tight_layout=False)
    shown = [f.team] if f.team else teams
    for team in shown:
        pts = [s for s in rows if s["team"] == team]
        color = _team_color(teams, team)
        if pts:
            goal = np.array([s["outcome"] == "Goal" for s in pts])
            x = np.array([s["plot_x"] for s in pts])
            y = np.array([s["plot_y"] for s in pts])
            size = 40 + 1400 * np.array([s["xg"] for s in pts])
            p.scatter(
                x[~goal],
                y[~goal],
                s=size[~goal],
                facecolors="none",
                edgecolors=color,
                linewidths=1.6,
                ax=ax,
                zorder=3,
            )
            p.scatter(
                x[goal],
                y[goal],
                s=size[goal],
                color=color,
                edgecolors=theme.SURFACE,
                linewidths=2,
                ax=ax,
                zorder=4,
            )
        _legend_dot(ax, color, f"{team}: {totals.get(team, 0):.2f} xG")
    _legend_dot(ax, theme.TEXT_SECONDARY, "Goal", filled=True)
    _legend_dot(ax, theme.TEXT_SECONDARY, "No goal (size = xG)", filled=False)
    # Left-aligned so it never runs into the attribution at bottom right.
    ax.legend(
        loc="upper left", bbox_to_anchor=(0.0, 0.0), ncol=4, handletextpad=0.3, columnspacing=1.5
    )
    fig.subplots_adjust(bottom=0.1)
    title = "Shot map: " + " vs ".join(f"{t} {totals.get(t, 0):.2f} xG" for t in shown)
    return ChartResult(
        "shot_map",
        title,
        theme.finish(fig, title),
        {"shots": rows, "xg_totals": dict(totals)},
        [s["event_id"] for s in rows],
        {**f.as_dict(), "source": source},
    )


def xg_timeline(events: pl.DataFrame, f: EventFilter, *, source: str = "model") -> ChartResult:
    """Cumulative xG race chart: one step line per team, goals marked and labelled."""
    import matplotlib.pyplot as plt

    theme.setup()
    teams, names = teams_of(events), theme.display_names(events)
    m = basic.xg_timeline(events, f, source=source)
    points = [{**p, "player": theme.short_name(p["player"], names)} for p in m.details["points"]]
    end_minute = max([90, *[p["minute"] for p in points]]) + 1
    fig, ax = plt.subplots(figsize=(10, 5.5))
    shown = [f.team] if f.team else teams
    label_slots: list[tuple[float, float]] = []  # placed goal labels, to avoid overlaps
    for team in shown:
        pts = [p for p in points if p["team"] == team]
        xs = [0] + [p["minute"] + p["second"] / 60 for p in pts] + [end_minute]
        ys = [0] + [p["cumulative_xg"] for p in pts] + [pts[-1]["cumulative_xg"] if pts else 0]
        color = _team_color(teams, team)
        ax.step(xs, ys, where="post", color=color, linewidth=2, label=team)
        for p in (p for p in pts if p["goal"]):
            x, y = p["minute"] + p["second"] / 60, p["cumulative_xg"]
            ax.scatter(
                [x], [y], s=64, color=color, edgecolors=theme.SURFACE, linewidths=2, zorder=3
            )
            near = sum(abs(x - lx) < 8 and abs(y - ly) < 0.4 for lx, ly in label_slots)
            label_slots.append((x, y))
            right_edge = x > end_minute - 20
            ax.annotate(
                f"{p['player']} {clock_minute(p['minute'])}'",
                (x, y),
                textcoords="offset points",
                xytext=(-6 if right_edge else 6, 8 + 12 * near),
                ha="right" if right_edge else "left",
                fontsize=8,
                color=theme.TEXT_SECONDARY,
            )
        ax.annotate(
            f"{team} {ys[-1]:.2f}",
            (end_minute, ys[-1]),
            textcoords="offset points",
            xytext=(6, 0),
            va="center",
            fontsize=9,
        )
    ax.set(xlabel="Minute", ylabel="Cumulative xG", xlim=(0, end_minute + 14))
    ax.grid(axis="y", color="#eeeeee", linewidth=0.8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left")
    fig.subplots_adjust(bottom=0.16, top=0.88)
    title = "xG race: " + " vs ".join(f"{t} {m.values.get(t, 0):.2f}" for t in shown)
    return ChartResult(
        "xg_timeline",
        title,
        theme.finish(fig, title),
        {"points": points, "totals": dict(m.values)},
        m.event_ids,
        m.filters,
    )


def pass_network_chart(events: pl.DataFrame, f: EventFilter, *, min_passes: int = 3) -> ChartResult:
    """Average positions (size = passes made) and links with >= `min_passes` completed
    passes in either direction (width = count)."""
    theme.setup()
    m = passing.pass_network(events, f)
    assert f.team is not None  # pass_network enforces it
    color, names = _team_color(teams_of(events), f.team), theme.display_names(events)
    nodes = {
        n["player"]: {**n, "name": theme.short_name(n["player"], names)} for n in m.details["nodes"]
    }
    pairs: dict[tuple[str, str], int] = {}
    for e in m.details["edges"]:
        key = (min(e["passer"], e["recipient"]), max(e["passer"], e["recipient"]))
        pairs[key] = pairs.get(key, 0) + e["passes"]
    links: list[dict[str, Any]] = [
        {"players": list(k), "passes": v}
        for k, v in pairs.items()
        if v >= min_passes and k[0] in nodes and k[1] in nodes
    ]
    p = theme.pitch()
    fig, ax = p.draw(figsize=theme.FIGSIZE, tight_layout=False)
    top = max([lk["passes"] for lk in links], default=1)
    for lk in links:
        a, b = (nodes[q] for q in lk["players"])
        p.lines(
            a["x"],
            a["y"],
            b["x"],
            b["y"],
            lw=0.8 + 6 * lk["passes"] / top,
            color=color,
            alpha=0.35,
            ax=ax,
            zorder=2,
        )
    most = max([n["passes_made"] for n in nodes.values()], default=1)
    for n in nodes.values():
        p.scatter(
            n["x"],
            n["y"],
            s=120 + 900 * n["passes_made"] / most,
            color=color,
            edgecolors=theme.SURFACE,
            linewidths=2,
            ax=ax,
            zorder=3,
        )
        p.annotate(
            n["name"],
            (n["x"], n["y"] - 4.5),
            ha="center",
            fontsize=8,
            color=theme.TEXT_PRIMARY,
            ax=ax,
            zorder=4,
        )
    lo, hi = m.filters["window_minutes"]
    window = f"minutes {lo}-{hi}" if hi is not None else f"from minute {lo}"
    title = f"{f.team} pass network ({window}, {m.details['total_passes']} completed passes)"
    data = {
        "nodes": list(nodes.values()),
        "links": links,
        "min_passes": min_passes,
        "window_minutes": [lo, hi],
    }
    return ChartResult(
        "pass_network", title, theme.finish(fig, title), data, m.event_ids, m.filters
    )


def pressure_heatmap(
    events: pl.DataFrame, f: EventFilter, *, bins: tuple[int, int] = (6, 4)
) -> ChartResult:
    """Where a team pressed: pressure counts on a 6 x 4 grid (team attacking left to
    right), each cell labelled with its count."""
    from matplotlib.colors import LinearSegmentedColormap

    theme.setup()
    if f.team is None:
        raise ValueError("pressure_heatmap needs a team")
    rows = apply_filter(events, f).filter(
        (pl.col("type") == "Pressure") & pl.col("location_x").is_not_null()
    )
    p = theme.pitch()
    fig, ax = p.draw(figsize=theme.FIGSIZE, tight_layout=False)
    stats = p.bin_statistic(
        rows["location_x"].to_numpy(), rows["location_y"].to_numpy(), statistic="count", bins=bins
    )
    cmap = LinearSegmentedColormap.from_list("faa_blues", ["#ffffff", *theme.SEQUENTIAL_BLUES])
    p.heatmap(stats, ax=ax, cmap=cmap, edgecolors=theme.SURFACE, linewidth=2, zorder=0)
    p.label_heatmap(
        stats,
        ax=ax,
        str_format="{:.0f}",
        color=theme.TEXT_PRIMARY,
        fontsize=11,
        ha="center",
        va="center",
    )
    counts = np.asarray(stats["statistic"]).astype(int).tolist()
    title = f"{f.team}: {rows.height} pressures (attacking left to right)"
    data = {"bins": {"x": bins[0], "y": bins[1]}, "counts": counts, "total": rows.height}
    return ChartResult(
        "pressure_heatmap", title, theme.finish(fig, title), data, ids(rows), f.as_dict()
    )


def xt_pass_map(
    events: pl.DataFrame, f: EventFilter, grid: XTGrid, *, top_n: int = 10
) -> ChartResult:
    """The `top_n` open-play passes and carries by xT added: numbered arrows on the
    pitch, with the ranked list beside it (so labels never collide)."""
    import matplotlib.pyplot as plt

    theme.setup()
    m = xt.xt_added(events, f, grid, by="player", top_n=top_n)
    teams, names = teams_of(events), theme.display_names(events)
    moves = [
        {**mv, "player": theme.short_name(mv["player"], names)} for mv in m.details["top_moves"]
    ]
    p = theme.pitch()
    fig = plt.figure(figsize=(13, 7))
    ax = fig.add_axes((0.02, 0.08, 0.68, 0.82))
    p.draw(ax=ax)
    side = fig.add_axes((0.72, 0.08, 0.27, 0.82))
    side.axis("off")
    for i, mv in enumerate(moves, start=1):
        color = _team_color(teams, mv["team"])
        (x0, y0), (x1, y1) = mv["start"], mv["end"]
        p.arrows(x0, y0, x1, y1, width=2, headwidth=5, color=color, ax=ax, zorder=3)
        p.scatter(
            x0, y0, s=170, color=theme.SURFACE, edgecolors=color, linewidths=1.6, ax=ax, zorder=4
        )
        p.annotate(
            str(i),
            (x0, y0),
            ha="center",
            va="center",
            fontsize=7,
            color=theme.TEXT_PRIMARY,
            ax=ax,
            zorder=5,
        )
        side.text(0, 1 - i * 0.075, f"{i}.", color=color, fontsize=10, fontweight="bold", va="top")
        when = f"{clock_minute(mv['minute'])}' {mv['type'].lower()}"
        line = f"{mv['player']} ({mv['team']}), {when}  +{mv['xt_added']:.3f}"
        side.text(0.08, 1 - i * 0.075, line, fontsize=9, va="top")
    title = f"Top {len(moves)} open-play moves by expected threat added" + (
        f": {f.team}" if f.team else ""
    )
    return ChartResult(
        "xt_pass_map",
        title,
        theme.finish(fig, title),
        {"moves": moves},
        [mv["event_id"] for mv in moves],
        m.filters,
    )


def set_piece_map(
    events: pl.DataFrame, f: EventFilter, *, kind: Literal["corner", "free_kick"] = "corner"
) -> ChartResult:
    """Set-piece deliveries from start to end, coloured by routine. Only three routines get
    their own colour (the scatter-safe limit); the rest are grey "Other". End markers are
    filled when the delivery led to a shot."""
    theme.setup()
    m = set_pieces.set_pieces(events, f, kind=kind)
    deliveries = m.details["deliveries"]
    ranked = [r for r, _ in sorted(m.details["by_routine"].items(), key=lambda kv: -kv[1]["count"])]
    named = sorted(ranked[: len(theme.CATEGORY_COLORS)])
    color_of = {r: theme.CATEGORY_COLORS[i] for i, r in enumerate(named)}
    p = theme.pitch()
    fig, ax = p.draw(figsize=theme.FIGSIZE, tight_layout=False)
    for d in deliveries:
        if d["end"][0] is None:
            continue
        color = color_of.get(d["routine"], theme.OTHER)
        p.lines(
            d["start"][0],
            d["start"][1],
            d["end"][0],
            d["end"][1],
            lw=1.4,
            color=color,
            alpha=0.7,
            ax=ax,
            zorder=2,
        )
        p.scatter(
            d["end"][0],
            d["end"][1],
            s=60,
            color=color if d["shots"] else theme.SURFACE,
            edgecolors=color,
            linewidths=1.6,
            ax=ax,
            zorder=3,
        )
    for r in named:
        stats = m.details["by_routine"][r]
        ax.plot(
            [],
            [],
            color=color_of[r],
            lw=2,
            label=f"{r}: {stats['count']} ({stats['led_to_shot']} led to a shot)",
        )
    if others := [r for r in ranked if r not in named]:
        n = sum(m.details["by_routine"][r]["count"] for r in others)
        ax.plot([], [], color=theme.OTHER, lw=2, label=f"other ({', '.join(others)}): {n}")
    # Deliveries all attack the right-hand goal, so the left half is free for the legend.
    ax.legend(loc="center left", bbox_to_anchor=(0.03, 0.5), title="Filled end = led to a shot")
    label = "Corners" if kind == "corner" else "Attacking free kicks"
    title = f"{label}: {len(deliveries)}" + (f" ({f.team})" if f.team else "")
    data = {"deliveries": deliveries, "by_routine": m.details["by_routine"], "colours": color_of}
    return ChartResult(
        "set_piece_map", title, theme.finish(fig, title), data, m.event_ids, m.filters
    )
