"""Player rankings: a team metric's counted events, credited to the player on each one.

A metric can be re-keyed by player only when its team value is a count of exactly the
events in its `event_ids` (or, for xG, their sum): shots, goals, passes and so on. Rates
(PPDA, pass completion) and metrics where the event's player is not the one the number
is about (an offside pass names the passer, not the player caught offside) are refused.
Own goals ("Own Goal For") count for the team but credit no player.
"""

from __future__ import annotations

import polars as pl

from faa.metrics.core import MetricResult, enrich, ids

BY_PLAYER = frozenset(
    {
        "shots", "shots_on_target", "goals", "xg", "passes", "pressures", "high_turnovers",
        "box_entries",
    }
)  # fmt: skip


def by_player(r: MetricResult, events: pl.DataFrame) -> MetricResult:
    """`r`'s counted events grouped by player: `values` per player, highest first (players
    with none are left out); `details.players` each player's team; `event_ids` the events
    credited."""
    if r.metric not in BY_PLAYER:
        raise ValueError(f"{r.metric} cannot be ranked by player; only {sorted(BY_PLAYER)}")
    rows = enrich(events).filter(
        pl.col("id").is_in(r.event_ids)
        & pl.col("player").is_not_null()
        & (pl.col("type") != "Own Goal For")
    )
    if r.metric == "xg":
        column = "xg" if r.filters.get("source", "model") == "model" else "statsbomb_xg"
        value = pl.col(column).fill_null(0).sum()
    else:
        value = pl.len()
    grouped = (
        rows.group_by("player", "team")
        .agg(value.alias("v"))
        .sort(["v", "player"], descending=[True, False])
    )
    values: dict[str, float | int | None] = {}
    players: list[dict[str, str]] = []
    for player, team, v in grouped.iter_rows():
        values[player] = round(float(v), 4) if r.metric == "xg" else int(v)
        players.append({"player": player, "team": team})
    return MetricResult(
        r.metric, values, r.unit, {**r.filters, "by": "player"}, ids(rows), {"players": players}
    )
