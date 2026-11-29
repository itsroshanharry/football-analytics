"""Pressing metrics: PPDA, pressures, counter-press regains and high turnovers.

All locations are in the acting team's frame (attacking x = 120), so "the opponent's
defensive 60%" for opponent passes is x <= 72 in the *opponent's* frame, and the
pressing team's attacking 60% is x >= 48 in *its own* frame.
"""

from __future__ import annotations

import polars as pl

from faa.metrics.core import (
    EventFilter,
    MetricResult,
    apply_filter,
    enrich,
    ids,
    teams_of,
    without_team,
)

# Defensive actions for PPDA (after Trainor): tackles, interceptions, fouls, and
# challenges (StatsBomb "Dribbled Past" is the defender's failed challenge).
PPDA_ACTIONS = ("Interception", "Foul Committed", "Dribbled Past")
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


# Event-based ball loss / regain definitions. StatsBomb only starts a new possession
# once the other team establishes control, so quick win-backs stay inside one
# possession; counting possessions would miss most of them (docs/FINDINGS.md D11).
WON = ("Won", "Success In Play", "Success Out")


def _losses(ev: pl.DataFrame) -> pl.DataFrame:
    """Open-play ball losses: incomplete pass (not out of play), miscontrol,
    dispossessed, failed dribble."""
    return ev.filter(
        ((pl.col("type") == "Pass") & (pl.col("outcome") == "Incomplete"))
        | pl.col("type").is_in(["Miscontrol", "Dispossessed"])
        | ((pl.col("type") == "Dribble") & (pl.col("outcome") == "Incomplete"))
    )


def _ball_wins(ev: pl.DataFrame) -> pl.DataFrame:
    """Ball-winning actions: successful recoveries, won interceptions, won tackles."""
    failed = pl.col("details").str.json_path_match("$.ball_recovery.recovery_failure") == "true"
    return ev.filter(
        ((pl.col("type") == "Ball Recovery") & ~failed.fill_null(False))
        | ((pl.col("type") == "Interception") & pl.col("outcome").is_in(WON))
        | (
            (pl.col("type") == "Duel")
            & (pl.col("duel_type") == "Tackle")
            & pl.col("outcome").is_in(WON)
        )
    )


def _back_on_ball(ev: pl.DataFrame) -> pl.DataFrame:
    """Events showing a team has the ball again: a ball win, or an on-ball action."""
    on_ball = ev.filter(
        pl.col("type").is_in(["Pass", "Carry", "Shot", "Dribble"])
        | ((pl.col("type") == "Ball Receipt*") & pl.col("outcome").is_null())
    )
    return pl.concat([_ball_wins(ev), on_ball])


def counterpress_regains(
    events: pl.DataFrame, f: EventFilter, *, window_s: float = COUNTERPRESS_WINDOW_S
) -> MetricResult:
    """Share of open-play ball losses the team won back within `window_s` seconds.

    For each loss (see `_losses`), find the team's next ball win or on-ball action
    after it. It counts as regained if that comes in the same period within
    `window_s`. Values = regain rate %; counts are in `details`.
    """
    # Losses come from the filter window; regains may fall just after it.
    whole = enrich(apply_filter(events, EventFilter(match_id=f.match_id))).sort("match_id", "index")
    ev = apply_filter(whole, without_team(f))
    losses = _losses(ev).select(
        "match_id", "team", "index", "period", "period_seconds", "id", "minute"
    )
    back = (
        _back_on_ball(whole)
        .select(
            "match_id",
            "team",
            "index",
            pl.col("period").alias("back_period"),
            pl.col("period_seconds").alias("back_seconds"),
            pl.col("id").alias("back_id"),
        )
        .sort("index")
    )
    joined = losses.sort("index").join_asof(
        back,
        on="index",
        by=["match_id", "team"],
        strategy="forward",
        allow_exact_matches=False,
        check_sortedness=False,  # both sides are sorted by index above
    )
    regained = joined.filter(
        (pl.col("back_period") == pl.col("period"))
        & ((pl.col("back_seconds") - pl.col("period_seconds")) <= window_s)
    )
    teams = [f.team] if f.team else teams_of(events)
    n_loss = {t: losses.filter(pl.col("team") == t).height for t in teams}
    n_reg = {t: regained.filter(pl.col("team") == t).height for t in teams}
    rate: dict[str, float | int | None] = {
        t: round(100 * n_reg[t] / n_loss[t], 1) if n_loss[t] else None for t in teams
    }
    return MetricResult(
        "counterpress_regains",
        rate,
        f"% of open-play losses regained within {window_s:g}s",
        {**f.as_dict(), "window_s": window_s},
        [str(x) for x in regained.filter(pl.col("team").is_in(teams))["back_id"].to_list()],
        {"losses": n_loss, "regains": n_reg},
    )


def high_turnovers(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Ball-winning actions (successful recoveries, won interceptions, won tackles) within
    40 units of the opponent's goal (x >= 80). `details.ending_in_shot` counts those
    followed by a shot from the same team in the same possession."""
    ev = enrich(apply_filter(events, without_team(f)))
    wins = _ball_wins(ev).filter(pl.col("location_x") >= HIGH_TURNOVER_MIN_X)
    shots = ev.filter(pl.col("type") == "Shot").select(
        "match_id", "possession", "team", pl.col("index").alias("shot_index")
    )
    with_shot = (
        wins.join(shots, on=["match_id", "possession", "team"], how="inner")
        .filter(pl.col("shot_index") > pl.col("index"))
        .unique("id")
    )
    teams = [f.team] if f.team else teams_of(events)
    return MetricResult(
        "high_turnovers",
        {t: wins.filter(pl.col("team") == t).height for t in teams},
        "ball wins",
        f.as_dict(),
        ids(wins.filter(pl.col("team").is_in(teams))),
        {"ending_in_shot": {t: with_shot.filter(pl.col("team") == t).height for t in teams}},
    )
