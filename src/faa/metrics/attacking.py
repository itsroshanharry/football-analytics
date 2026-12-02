"""Attacking entries: how often a team gets the ball into the opponent's penalty area.

A box entry is a completed pass, or a carry, that starts outside the penalty area and
ends inside it (x >= 102, 18 <= y <= 62 in the attacking frame; StatsBomb's box). Per
possession, entries are divided by the team's possessions in the window: possessions
are StatsBomb's, counted by `possession_team`, so the rate reads "box entries per
spell on the ball". Zone filters do not apply: the zone is part of the definition.
"""

from __future__ import annotations

import polars as pl

from faa.metrics.core import EventFilter, MetricResult, apply_filter, ids, teams_of
from faa.metrics.set_pieces import BOX_X, BOX_Y_HIGH, BOX_Y_LOW


def _in_box(x: str, y: str) -> pl.Expr:
    return (pl.col(x) >= BOX_X) & pl.col(y).is_between(BOX_Y_LOW, BOX_Y_HIGH)


def box_entries(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Box entries per team; details: passes vs carries, possessions, and entries per
    possession (rounded to 2 dp; None if the team had no possession in the window)."""
    window = EventFilter(f.match_id, f.team, f.player, f.period, f.minute_from, f.minute_to)
    moves = apply_filter(events, window).filter(
        ((pl.col("type") == "Pass") & pl.col("outcome").is_null()) | (pl.col("type") == "Carry")
    )
    entries = moves.filter(_in_box("end_x", "end_y") & ~_in_box("location_x", "location_y"))
    teams = [f.team] if f.team else teams_of(events)
    # Possessions: every StatsBomb possession the team had in the time window.
    timing = EventFilter(f.match_id, None, None, f.period, f.minute_from, f.minute_to)
    spells = apply_filter(events, timing).select("possession_team", "possession").unique()
    values: dict[str, float | int | None] = {}
    by_type: dict[str, dict[str, int]] = {}
    possessions: dict[str, int] = {}
    rate: dict[str, float | None] = {}
    for team in teams:
        mine = entries.filter(pl.col("team") == team)
        passes = mine.filter(pl.col("type") == "Pass").height
        values[team] = mine.height
        by_type[team] = {"passes": passes, "carries": mine.height - passes}
        possessions[team] = spells.filter(pl.col("possession_team") == team).height
        rate[team] = round(mine.height / possessions[team], 2) if possessions[team] else None
    return MetricResult(
        "box_entries",
        values,
        "box entries",
        f.as_dict(),
        ids(entries),
        {"by_type": by_type, "possessions": possessions, "per_possession": rate,
         "definition": "completed passes and carries from outside the box to inside it"},
    )  # fmt: skip


def box_entries_per_possession(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Box entries divided by possessions, per team (the counts are in `details`)."""
    r = box_entries(events, f)
    return MetricResult(
        "box_entries_per_possession",
        r.details["per_possession"],
        "box entries per possession",
        r.filters,
        r.event_ids,
        {"entries": dict(r.values), "possessions": r.details["possessions"],
         "by_type": r.details["by_type"], "definition": r.details["definition"]},
    )  # fmt: skip


def offsides(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Times each team was caught offside. StatsBomb records offside two ways: a pass
    whose outcome is "Pass Offside" (the passer's team), and a standalone "Offside"
    event (the offside player's team); both count. `details.caught_opponent_offside` is
    the same count from the defending side (a high line or offside trap shows here)."""
    window = EventFilter(f.match_id, None, f.player, f.period, f.minute_from, f.minute_to)
    rows = apply_filter(events, window).filter(
        ((pl.col("type") == "Pass") & (pl.col("outcome") == "Pass Offside"))
        | (pl.col("type") == "Offside")
    )
    all_teams = teams_of(events)
    teams = [f.team] if f.team else all_teams
    by_type: dict[str, dict[str, int]] = {}
    counts: dict[str, int] = {}
    for team in all_teams:
        mine = rows.filter(pl.col("team") == team)
        passes = mine.filter(pl.col("type") == "Pass").height
        counts[team] = mine.height
        by_type[team] = {"offside_passes": passes, "offside_events": mine.height - passes}
    caught = {t: sum(n for o, n in counts.items() if o != t) for t in teams}
    used = rows.filter(pl.col("team").is_in(teams))
    return MetricResult(
        "offsides",
        {t: counts.get(t, 0) for t in teams},
        "times caught offside",
        f.as_dict(),
        ids(used),
        {"by_type": {t: by_type[t] for t in teams if t in by_type},
         "caught_opponent_offside": caught},
    )  # fmt: skip
