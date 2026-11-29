"""Basic match stats: shots, goals, xG, passes and possession.

Shot frames need an `xg` column (our model, from `shots_enriched`). The DuckDB reader
adds it, and `statsbomb_xg` comes from `enrich`.
"""

from __future__ import annotations

import polars as pl

from faa.metrics.core import EventFilter, MetricResult, apply_filter, enrich, ids, teams_of

# Exact StatsBomb spellings ("Saved to Post", lower-case "to"). "Saved Off Target" is a
# save of a shot that was going wide, so it is not on target.
ON_TARGET = ("Goal", "Saved", "Saved to Post")


def _per_team(
    events: pl.DataFrame, f: EventFilter, rows: pl.DataFrame, value: pl.Expr
) -> dict[str, float | int | None]:
    """`value` aggregated per team over `rows`. Every team in the match is present (0 if none)."""
    teams = [f.team] if f.team else teams_of(events)
    got = dict(rows.group_by("team").agg(value.alias("v")).iter_rows()) if rows.height else {}
    return {t: got.get(t, 0) for t in teams}


def shots(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    rows = apply_filter(events, f).filter(pl.col("type") == "Shot")
    return MetricResult(
        "shots", _per_team(events, f, rows, pl.len()), "shots", f.as_dict(), ids(rows)
    )


def shots_on_target(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    rows = apply_filter(events, f).filter(
        (pl.col("type") == "Shot") & pl.col("outcome").is_in(ON_TARGET)
    )
    return MetricResult(
        "shots_on_target", _per_team(events, f, rows, pl.len()), "shots", f.as_dict(), ids(rows)
    )


def goals(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Goals scored, own goals credited to the team that benefited ("Own Goal For")."""
    rows = apply_filter(events, f).filter(
        ((pl.col("type") == "Shot") & (pl.col("outcome") == "Goal"))
        | (pl.col("type") == "Own Goal For")
    )
    n_own = rows.filter(pl.col("type") == "Own Goal For").height
    return MetricResult(
        "goals",
        _per_team(events, f, rows, pl.len()),
        "goals",
        f.as_dict(),
        ids(rows),
        {"own_goals_included": n_own},
    )


def xg(events: pl.DataFrame, f: EventFilter, *, source: str = "model") -> MetricResult:
    """Total expected goals. `source`: "model" (our xG) or "statsbomb"."""
    column = "xg" if source == "model" else "statsbomb_xg"
    rows = apply_filter(enrich(events), f).filter(pl.col("type") == "Shot")
    non_pen = rows.filter(pl.col("shot_type") != "Penalty")
    return MetricResult(
        "xg",
        {
            k: round(float(v or 0), 4)
            for k, v in _per_team(events, f, rows, pl.col(column).sum()).items()
        },
        "expected goals",
        {**f.as_dict(), "source": source},
        ids(rows),
        {
            "non_penalty_xg": {
                k: round(float(v or 0), 4)
                for k, v in _per_team(events, f, non_pen, pl.col(column).sum()).items()
            }
        },
    )


def xg_timeline(events: pl.DataFrame, f: EventFilter, *, source: str = "model") -> MetricResult:
    """Cumulative xG after each shot, per team (for the xG race chart)."""
    column = "xg" if source == "model" else "statsbomb_xg"
    rows = (
        apply_filter(enrich(events), f)
        .filter(pl.col("type") == "Shot")
        .sort("period", "period_seconds")
        .with_columns(pl.col(column).cum_sum().over("team").alias("cumulative_xg"))
    )
    points = [
        {
            "team": r["team"],
            "period": r["period"],
            "minute": r["minute"],
            "second": r["second"],
            "xg": round(float(r[column] or 0), 4),
            "cumulative_xg": round(float(r["cumulative_xg"] or 0), 4),
            "goal": r["outcome"] == "Goal",
            "player": r["player"],
            "event_id": r["id"],
        }
        for r in rows.iter_rows(named=True)
    ]
    totals = {t: 0.0 for t in ([f.team] if f.team else teams_of(events))}
    for p in points:
        totals[p["team"]] = p["cumulative_xg"]
    return MetricResult(
        "xg_timeline",
        totals,
        "expected goals",
        {**f.as_dict(), "source": source},
        ids(rows),
        {"points": points},
    )


def passes(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Passes attempted, with completed passes and completion % in `details`.
    A pass is complete when StatsBomb records no outcome."""
    rows = apply_filter(events, f).filter(pl.col("type") == "Pass")
    attempted = _per_team(events, f, rows, pl.len())
    completed = _per_team(events, f, rows.filter(pl.col("outcome").is_null()), pl.len())
    pct = {
        t: round(100 * float(completed[t] or 0) / float(n), 1) if n else None
        for t, n in attempted.items()
    }
    return MetricResult(
        "passes",
        attempted,
        "passes",
        f.as_dict(),
        ids(rows),
        {"completed": completed, "completion_pct": pct},
    )


def pass_completion(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    p = passes(events, f)
    return MetricResult(
        "pass_completion", p.details["completion_pct"], "%", p.filters, p.event_ids, p.details
    )


def possession_share(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Possession % as each team's share of all passes in the window (pass share).
    Always computed over both teams, even when `f.team` is set."""
    both = EventFilter(f.match_id, None, None, f.period, f.minute_from, f.minute_to, f.zone)
    rows = apply_filter(events, both).filter(pl.col("type") == "Pass")
    counts = _per_team(events, both, rows, pl.len())
    total = sum(int(v or 0) for v in counts.values())
    share = {t: round(100 * int(v or 0) / total, 1) if total else None for t, v in counts.items()}
    if f.team:
        share = {f.team: share.get(f.team)}
    return MetricResult(
        "possession_share",
        share,
        "% of passes",
        f.as_dict(),
        ids(rows),
        {"passes": counts, "method": "pass share"},
    )
