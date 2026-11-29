"""Pressing metrics: PPDA, pressures, counter-press regains and high turnovers.

All locations are in the acting team's frame (attacking x = 120), so "the opponent's
defensive 60%" for opponent passes is x <= 72 in the *opponent's* frame, and the
pressing team's attacking 60% is x >= 48 in *its own* frame.
"""

from __future__ import annotations

import polars as pl

from faa.metrics.core import EventFilter, MetricResult, apply_filter, enrich, ids, teams_of
from faa.metrics.possessions import build_possessions

# Defensive actions for PPDA (after Trainor): tackles, interceptions, fouls, and
# challenges (StatsBomb "Dribbled Past" is the defender's failed challenge).
PPDA_ACTIONS = ("Interception", "Foul Committed", "Dribbled Past")
OPEN_PLAY = ("Regular Play", "From Counter")
COUNTERPRESS_WINDOW_S = 5.0
HIGH_TURNOVER_MIN_X = 80.0  # within 40 units (~yards) of the opponent's goal


def _opponent(teams: list[str], team: str) -> str | None:
    return next((t for t in teams if t != team), None)


def ppda(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Passes Allowed Per Defensive Action: opponent passes in their own defensive 60%,
    divided by this team's defensive actions in its attacking 60%. Lower = more intense
    press. `None` when a team made no qualifying defensive action. Zone filters do not
    apply: the zones are part of the definition."""
    window = apply_filter(
        enrich(events), EventFilter(f.match_id, None, None, f.period, f.minute_from, f.minute_to)
    )
    teams = teams_of(events)
    values: dict[str, float | int | None] = {}
    detail: dict[str, dict[str, int]] = {}
    used: list[str] = []
    for team in [f.team] if f.team else teams:
        opp = _opponent(teams, team)
        opp_passes = window.filter(
            (pl.col("team") == opp) & (pl.col("type") == "Pass") & (pl.col("location_x") <= 72)
        )
        actions = window.filter(
            (pl.col("team") == team)
            & (pl.col("location_x") >= 48)
            & (
                pl.col("type").is_in(PPDA_ACTIONS)
                | ((pl.col("type") == "Duel") & (pl.col("duel_type") == "Tackle"))
            )
        )
        values[team] = round(opp_passes.height / actions.height, 2) if actions.height else None
        detail[team] = {"opponent_passes": opp_passes.height, "defensive_actions": actions.height}
        used += ids(actions) + ids(opp_passes)
    return MetricResult(
        "ppda", values, "passes per defensive action", f.as_dict(), used, {"counts": detail}
    )


def pressures(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Pressure events per team, with a split by pitch third and the counter-press share
    (StatsBomb flags pressures within 5 s of an open-play turnover as `counterpress`)."""
    rows = apply_filter(events, f).filter(pl.col("type") == "Pressure")
    teams = [f.team] if f.team else teams_of(events)
    third = (
        pl.when(pl.col("location_x") < 40)
        .then(pl.lit("defensive_third"))
        .when(pl.col("location_x") < 80)
        .then(pl.lit("middle_third"))
        .otherwise(pl.lit("final_third"))
    )
    by_third = {
        t: {k: 0 for k in ("defensive_third", "middle_third", "final_third")} for t in teams
    }
    for team, zone, n in rows.group_by("team", third.alias("third")).len().iter_rows():
        by_third[team][zone] = n
    counter = {t: rows.filter((pl.col("team") == t) & pl.col("counterpress")).height for t in teams}
    return MetricResult(
        "pressures",
        {t: rows.filter(pl.col("team") == t).height for t in teams},
        "pressures",
        f.as_dict(),
        ids(rows),
        {"by_third": by_third, "counterpressures": counter},
    )


def counterpress_regains(
    events: pl.DataFrame, f: EventFilter, *, window_s: float = COUNTERPRESS_WINDOW_S
) -> MetricResult:
    """Open-play ball losses after which the team won the ball back within `window_s`.

    A loss is a possession of the team followed by an opponent possession that starts
    in open play (not a restart). It is regained if the team's next possession starts
    in the same period within `window_s` of the loss. Values = regain rate %; counts
    are in `details`. The time filters apply to the moment of the loss.
    """
    pos = build_possessions(events)
    if f.match_id is not None:
        pos = pos.filter(pl.col("match_id") == f.match_id)
    pos = pos.sort("match_id", "possession").with_columns(
        pl.col("team").shift(-1).over("match_id").alias("next_team"),
        pl.col("play_pattern").shift(-1).over("match_id").alias("next_pattern"),
        pl.col("start_seconds").shift(-1).over("match_id").alias("loss_seconds"),
        pl.col("start_minute").shift(-1).over("match_id").alias("loss_minute"),
        pl.col("period").shift(-1).over("match_id").alias("loss_period"),
        pl.col("team").shift(-2).over("match_id").alias("then_team"),
        pl.col("start_seconds").shift(-2).over("match_id").alias("then_seconds"),
        pl.col("period").shift(-2).over("match_id").alias("then_period"),
        pl.col("start_event_id").shift(-2).over("match_id").alias("regain_event_id"),
    )
    losses = pos.filter(
        (pl.col("next_team") != pl.col("team")) & pl.col("next_pattern").is_in(OPEN_PLAY)
    )
    if f.period is not None:
        losses = losses.filter(pl.col("loss_period") == f.period)
    if f.minute_from is not None:
        losses = losses.filter(pl.col("loss_minute") >= f.minute_from)
    if f.minute_to is not None:
        losses = losses.filter(pl.col("loss_minute") < f.minute_to)
    regained = losses.filter(
        (pl.col("then_team") == pl.col("team"))
        & (pl.col("then_period") == pl.col("loss_period"))
        & ((pl.col("then_seconds") - pl.col("loss_seconds")) <= window_s)
    )
    teams = [f.team] if f.team else teams_of(events)
    n_loss = {t: losses.filter(pl.col("team") == t).height for t in teams}
    n_reg = {t: regained.filter(pl.col("team") == t).height for t in teams}
    rate: dict[str, float | int | None] = {
        t: round(100 * n_reg[t] / n_loss[t], 1) if n_loss[t] else None for t in teams
    }
    reg_ids = [
        str(x) for x in regained.filter(pl.col("team").is_in(teams))["regain_event_id"].to_list()
    ]
    return MetricResult(
        "counterpress_regains",
        rate,
        f"% of open-play losses regained within {window_s:g}s",
        {**f.as_dict(), "window_s": window_s},
        reg_ids,
        {"losses": n_loss, "regains": n_reg},
    )


def high_turnovers(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Open-play possessions a team starts within 40 units of the opponent's goal
    (first own-team event at x >= 80, after an opponent possession). `details` holds
    how many ended in a shot."""
    pos = build_possessions(events)
    if f.match_id is not None:
        pos = pos.filter(pl.col("match_id") == f.match_id)
    pos = pos.sort("match_id", "possession").with_columns(
        pl.col("team").shift(1).over("match_id").alias("prev_team")
    )
    rows = pos.filter(
        pl.col("play_pattern").is_in(OPEN_PLAY)
        & (pl.col("prev_team") != pl.col("team"))
        & (pl.col("start_x") >= HIGH_TURNOVER_MIN_X)
    )
    if f.period is not None:
        rows = rows.filter(pl.col("period") == f.period)
    if f.minute_from is not None:
        rows = rows.filter(pl.col("start_minute") >= f.minute_from)
    if f.minute_to is not None:
        rows = rows.filter(pl.col("start_minute") < f.minute_to)
    teams = [f.team] if f.team else teams_of(events)
    return MetricResult(
        "high_turnovers",
        {t: rows.filter(pl.col("team") == t).height for t in teams},
        "possessions",
        f.as_dict(),
        [str(x) for x in rows.filter(pl.col("team").is_in(teams))["start_event_id"].to_list()],
        {
            "ending_in_shot": {
                t: rows.filter((pl.col("team") == t) & (pl.col("shots") > 0)).height for t in teams
            }
        },
    )
