"""The analyst tools (PLAN.md §6.4): one registry, used by the MCP server and, in
Phase 4, by the agent in-process.

Each tool has a pydantic input model (unknown fields are rejected) and returns
`{"result": ..., "provenance": ...}`. All numbers come from `faa.metrics` / trained
models, never from the LLM.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from faa.metrics import attacking, basic, passing, pressing, set_pieces, xt
from faa.metrics.aggregate import (
    COMPUTED_FROM,
    SUMMED,
    TOURNAMENT_METRICS,
    differences,
    leader,
    per_90,
    tournament_table,
    window_minutes,
)
from faa.metrics.core import EventFilter, MetricResult
from faa.metrics.players import BY_PLAYER, by_player
from faa.tools.context import MAX_GET_EVENTS, ToolContext, ToolError, ToolOutput, cap_lists
from faa.tools.query import QuerySpec, compile_query

STAGES = ("Group Stage", "Round of 16", "Quarter-finals", "Semi-finals", "3rd Place Final", "Final")
ZoneName = Literal["defensive_third", "middle_third", "final_third", "own_half", "opp_half", "box"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- metric catalogue ----------------------------------------------------------------


@dataclass(frozen=True)
class MetricDef:
    fn: Callable[..., MetricResult]
    description: str
    options: tuple[str, ...] = ()
    needs_team: bool = False
    needs_grid: bool = False


METRICS: dict[str, MetricDef] = {
    "shots": MetricDef(basic.shots, "Shot attempts per team (shootouts excluded)."),
    "shots_on_target": MetricDef(basic.shots_on_target, "Shots that were goals or saved."),
    "goals": MetricDef(
        basic.goals, "Goals per team; own goals credited to the team that benefited."
    ),
    "xg": MetricDef(
        basic.xg,
        "Expected goals (our model; source='statsbomb' for StatsBomb's). Details include "
        "non-penalty xG.",
        ("source",),
    ),
    "xg_timeline": MetricDef(
        basic.xg_timeline, "Cumulative xG after each shot, per team.", ("source",)
    ),
    "passes": MetricDef(basic.passes, "Passes attempted; details: completed and completion %."),
    "pass_completion": MetricDef(basic.pass_completion, "Pass completion % per team."),
    "possession_share": MetricDef(
        basic.possession_share, "Possession % as each team's share of passes."
    ),
    "ppda": MetricDef(
        pressing.ppda, "Passes allowed per defensive action (lower = more intense press)."
    ),
    "pressures": MetricDef(
        pressing.pressures, "Pressure events per team, by third, with the counter-press share."
    ),
    "counterpress_regains": MetricDef(
        pressing.counterpress_regains, "% of open-play ball losses won back within 5 seconds."
    ),
    "high_turnovers": MetricDef(
        pressing.high_turnovers,
        "Ball wins within 40 units of the opponent's goal; details: how many led to a shot.",
    ),
    "pass_network": MetricDef(
        passing.pass_network,
        "Completed passes between teammates and average positions (until the first substitution "
        "by default). Needs team.",
        needs_team=True,
    ),
    "xt_added": MetricDef(
        xt.xt_added,
        "Expected threat added by successful open-play passes and carries, by team or player.",
        ("by", "move_type", "progressive_only", "top_n"),
        needs_grid=True,
    ),
    "box_entries": MetricDef(
        attacking.box_entries,
        "Completed passes and carries from outside the opponent's box to inside it, per "
        "team; details: passes vs carries, possessions and entries per possession.",
    ),
    "box_entries_per_possession": MetricDef(
        attacking.box_entries_per_possession,
        "Box entries divided by the team's possessions (higher = gets into the box more "
        "often per spell on the ball); details: the entry and possession counts.",
    ),
    "offsides": MetricDef(
        attacking.offsides,
        "Times each team was caught offside (offside passes plus offside events); details: "
        "caught_opponent_offside, how often each team caught its opponent offside.",
    ),
    "set_pieces": MetricDef(
        set_pieces.set_pieces,
        "Corner (kind='corner') or attacking free-kick routines and the shots, xG and goals they "
        "led to.",
        ("kind",),
    ),
}
MetricName = Literal[
    "shots",
    "shots_on_target",
    "goals",
    "xg",
    "xg_timeline",
    "passes",
    "pass_completion",
    "possession_share",
    "ppda",
    "pressures",
    "counterpress_regains",
    "high_turnovers",
    "pass_network",
    "xt_added",
    "box_entries",
    "box_entries_per_possession",
    "offsides",
    "set_pieces",
]


# --- inputs --------------------------------------------------------------------------


class ListMatchesIn(_In):
    team: str | None = Field(None, description="Only matches involving this team")
    stage: (
        Literal[
            "Group Stage",
            "Round of 16",
            "Quarter-finals",
            "Semi-finals",
            "3rd Place Final",
            "Final",
        ]
        | None
    ) = None
    date_from: str | None = Field(None, description="YYYY-MM-DD, inclusive")
    date_to: str | None = Field(None, description="YYYY-MM-DD, inclusive")


class MatchSummaryIn(_In):
    match_id: int


class ListMetricsIn(_In):
    pass


class WindowIn(_In):
    match_id: int
    team: str | None = Field(None, description="Team name; omit for both teams")
    player: str | None = Field(None, description="Player full or common name")
    period: int | None = Field(None, ge=1, le=4)
    minute_from: int | None = Field(
        None, ge=0, le=130, description="Elapsed minute, inclusive (0-30 = first 30 minutes)"
    )
    minute_to: int | None = Field(None, ge=0, le=131, description="Elapsed minute, exclusive")
    zone: ZoneName | None = None


class _XTOptions(_In):
    source: Literal["model", "statsbomb"] | None = Field(None, description="xg / xg_timeline only")
    by: Literal["team", "player"] | None = Field(
        None,
        description="'player' ranks players instead of teams: xt_added, and (in compute_metric "
        "and tournament_metric) " + ", ".join(sorted(BY_PLAYER)),
    )
    move_type: Literal["pass", "carry"] | None = Field(None, description="xt_added only")
    progressive_only: bool | None = Field(None, description="xt_added only")


class _MetricOptions(_XTOptions):
    top_n: int | None = Field(None, ge=1, le=20, description="xt_added only: top moves listed")
    kind: Literal["corner", "free_kick"] | None = Field(None, description="set_pieces only")


class ComputeMetricIn(WindowIn, _MetricOptions):
    name: MetricName


class SideIn(WindowIn):
    label: str | None = Field(None, description="Short name for this side, e.g. 'after 60'")


class CompareMetricIn(_MetricOptions):
    name: MetricName
    a: SideIn = Field(description="The baseline (e.g. minutes 0-60, or team A)")
    b: SideIn = Field(description="Compared with a: differences are b - a")


TournamentMetricName = Literal[
    "shots",
    "shots_on_target",
    "goals",
    "xg",
    "passes",
    "pass_completion",
    "possession_share",
    "ppda",
    "pressures",
    "counterpress_regains",
    "high_turnovers",
    "xt_added",
    "box_entries",
    "box_entries_per_possession",
    "offsides",
]


class TournamentMetricIn(_XTOptions):
    name: TournamentMetricName
    team: str | None = Field(None, description="Only this team's matches and values")
    player: str | None = Field(None, description="Only this player's events, in matches played")
    stage: (
        Literal[
            "Group Stage",
            "Round of 16",
            "Quarter-finals",
            "Semi-finals",
            "3rd Place Final",
            "Final",
        ]
        | None
    ) = None
    period: int | None = Field(None, ge=1, le=4)
    minute_from: int | None = Field(None, ge=0, le=130, description="Elapsed minute, inclusive")
    minute_to: int | None = Field(None, ge=0, le=131, description="Elapsed minute, exclusive")
    zone: ZoneName | None = None
    limit: int = Field(10, ge=1, le=50, description="Ranked rows returned")


class MakeChartIn(WindowIn):
    chart: Literal[
        "shot_map",
        "xg_timeline",
        "pass_network",
        "pressure_heatmap",
        "xt_pass_map",
        "set_piece_map",
    ]
    kind: Literal["corner", "free_kick"] | None = Field(None, description="set_piece_map only")
    top_n: int | None = Field(None, ge=1, le=20, description="xt_pass_map only")


class GetEventsIn(_In):
    event_ids: list[str] | None = Field(
        None, max_length=MAX_GET_EVENTS, description=f"Up to {MAX_GET_EVENTS} StatsBomb event UUIDs"
    )
    handle: str | None = Field(None, description="An event_ids_handle from an earlier result")
    offset: int = Field(0, ge=0, description="With handle: start position")


# --- helpers -------------------------------------------------------------------------


def _filter(ctx: ToolContext, p: WindowIn) -> EventFilter:
    return EventFilter(
        match_id=p.match_id,
        team=ctx.resolve_team(p.team, p.match_id),
        player=ctx.resolve_player(p.player, p.match_id),
        period=p.period,
        minute_from=p.minute_from,
        minute_to=p.minute_to,
        zone=p.zone,
    )


def _jsonable(obj: Any) -> Any:
    return json.loads(json.dumps(obj, default=str))


NAME_FIELDS = frozenset({"player", "passer", "recipient", "pass_recipient"})


def _common_names(obj: Any, names: dict[str, str], *, keys_are_players: bool = False) -> Any:
    """Swap StatsBomb's full legal names for common names ("Lionel Messi") in tool output.
    The resolver accepts both forms, so the agent can pass either back in."""
    if isinstance(obj, dict):
        return {
            (names.get(k, k) if keys_are_players else k): (
                names.get(v, v)
                if k in NAME_FIELDS and isinstance(v, str)
                else _common_names(v, names)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        if obj and all(isinstance(v, str) for v in obj):
            return [names.get(v, v) for v in obj]  # e.g. pass-network link players
        return [_common_names(v, names) for v in obj]
    return obj


# --- tools ---------------------------------------------------------------------------


def list_matches(ctx: ToolContext, p: ListMatchesIn) -> ToolOutput:
    df = ctx.db.matches()
    if p.team:
        team = ctx.resolve_team(p.team, None)
        df = df.filter((pl.col("home_team") == team) | (pl.col("away_team") == team))
    if p.stage:
        df = df.filter(pl.col("stage") == p.stage)
    if p.date_from:
        df = df.filter(pl.col("match_date") >= p.date_from)
    if p.date_to:
        df = df.filter(pl.col("match_date") <= p.date_to)
    cols = ["match_id", "match_date", "stage", "home_team", "away_team", "home_score", "away_score"]
    rows = df.select(cols).to_dicts()
    return ToolOutput(
        {
            "result": {
                "matches": rows,
                "count": len(rows),
                "note": "Scores exclude penalty shootouts."
                if rows
                else "No match fits all these filters. Teams play in several stages: if you "
                "guessed a stage, retry with only the team(s).",
            },
            "provenance": ctx.provenance("list_matches", p.model_dump(), row_count=len(rows)),
        }
    )


GOALS_SQL = """
    SELECT e.id, e.minute, e.type, e.team, coalesce(l.nickname, e.player) AS player,
           json_extract_string(e.details, '$.shot.type.name') AS kind
    FROM events e
    LEFT JOIN lineups l ON l.match_id = e.match_id AND l.player_id = e.player_id
    WHERE e.match_id = ? AND e.period < 5
      AND ((e.type = 'Shot' AND e.outcome = 'Goal') OR e.type = 'Own Goal Against')
    ORDER BY e.index
"""


def _goals(
    ctx: ToolContext, match_id: int, teams: list[str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Goals in normal and extra time (shootouts excluded), with scorer and minute. An own
    goal is credited to the other team and flagged."""
    goals, ids = [], []
    for eid, minute, typ, team, player, kind in ctx.db.con.execute(
        GOALS_SQL, [match_id]
    ).fetchall():
        own = typ == "Own Goal Against"
        credited = next((t for t in teams if t != team), team) if own else team
        goals.append(
            {"minute": minute, "team": credited, "player": player,
             "kind": "Own goal" if own else (kind or "Open Play")}
        )  # fmt: skip
        ids.append(str(eid))
    return goals, ids


def get_match_summary(ctx: ToolContext, p: MatchSummaryIn) -> ToolOutput:
    m = ctx.match(p.match_id)
    ev = ctx.events(p.match_id)
    f = EventFilter(match_id=p.match_id)
    parts = {
        "shots": basic.shots(ev, f),
        "shots_on_target": basic.shots_on_target(ev, f),
        "goals": basic.goals(ev, f),
        "xg": basic.xg(ev, f),
        "xg_statsbomb": basic.xg(ev, f, source="statsbomb"),
        "possession_share": basic.possession_share(ev, f),
        "pass_completion": basic.pass_completion(ev, f),
    }
    stats = {
        team: {name: r.values.get(team) for name, r in parts.items()}
        for team in (m["home_team"], m["away_team"])
    }
    goals, goal_ids = _goals(ctx, p.match_id, [m["home_team"], m["away_team"]])
    scorers: dict[str, dict[str, int]] = {}
    for g in goals:
        if g["kind"] != "Own goal":
            by_team = scorers.setdefault(g["team"], {})
            by_team[g["player"]] = by_team.get(g["player"], 0) + 1
    lineup_rows = ctx.db.con.execute(
        "SELECT team, coalesce(nickname, player) AS name, jersey_number, started, played, "
        "positions "
        "FROM lineups WHERE match_id = ? ORDER BY team, started DESC, jersey_number",
        [p.match_id],
    ).fetchall()
    lineups: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for team, name, jersey, started, played, positions in lineup_rows:
        if not played:
            continue
        first = (json.loads(positions) or [{}])[0].get("position")
        group = "starting_xi" if started else "substitutes_used"
        lineups.setdefault(team, {"starting_xi": [], "substitutes_used": []})[group].append(
            {"player": name, "jersey": jersey, "position": first}
        )
    result = {
        "match_id": m["match_id"],
        "date": m["match_date"],
        "stage": m["stage"],
        "home_team": m["home_team"],
        "away_team": m["away_team"],
        "score": {m["home_team"]: m["home_score"], m["away_team"]: m["away_score"]},
        "score_note": "Excludes any penalty shootout.",
        "goals": goals,
        "scorers": scorers,
        "stadium": m["stadium"],
        "referee": m["referee"],
        "stats": stats,
        "lineups": lineups,
    }
    ids = parts["shots"].event_ids + parts["goals"].event_ids + goal_ids
    return ToolOutput(
        {
            "result": _jsonable(result),
            "provenance": ctx.provenance("get_match_summary", p.model_dump(), ids),
        }
    )


def list_metrics(ctx: ToolContext, p: ListMetricsIn) -> ToolOutput:
    rows = [
        {
            "name": name,
            "description": d.description,
            "options": list(d.options),
            "needs_team": d.needs_team,
            "available": not (d.needs_grid and ctx.grid is None),
        }
        for name, d in METRICS.items()
    ]
    filters = [
        "match_id (required)",
        "team",
        "player",
        "period",
        "minute_from",
        "minute_to",
        "zone",
    ]
    return ToolOutput(
        {
            "result": {
                "metrics": rows,
                "filters": filters,
                "minutes": "elapsed minutes; minute_to is exclusive",
            },
            "provenance": ctx.provenance("list_metrics", {}),
        }
    )


OPTION_NAMES = ("source", "by", "move_type", "progressive_only", "top_n", "kind")


def _metric_kwargs(ctx: ToolContext, name: str, p: BaseModel) -> dict[str, Any]:
    """The metric's options from the input, rejecting ones that don't apply."""
    d = METRICS[name]
    given = {k: getattr(p, k, None) for k in OPTION_NAMES}
    stray = [k for k, v in given.items() if v is not None and k not in d.options]
    if stray:
        accepted = list(d.options) or "none"
        raise ToolError(
            f"Option(s) {stray} do not apply to metric {name!r}; it accepts {accepted}."
        )
    kwargs = {k: v for k, v in given.items() if v is not None}
    if d.needs_grid:
        if ctx.grid is None:
            raise ToolError("xT grid not available: run `uv run faa xt fit`.")
        kwargs["grid"] = ctx.grid
    return kwargs


def _per_player(name: str, p: BaseModel) -> bool:
    """Whether by='player' asks to credit a counted metric to players. xt_added is not
    included: its own `by` option does that inside the metric."""
    if getattr(p, "by", None) != "player" or name == "xt_added":
        return False
    if name not in BY_PLAYER:
        raise ToolError(f"by='player' works for xt_added and {sorted(BY_PLAYER)}, not {name!r}.")
    return True


def _player_kwargs(ctx: ToolContext, name: str, p: BaseModel) -> tuple[dict[str, Any], bool]:
    """The metric's options, and whether the result is to be credited to players."""
    per_player = _per_player(name, p)
    options = p.model_copy(update={"by": None}) if per_player else p
    return _metric_kwargs(ctx, name, options), per_player


def _run_metric(
    ctx: ToolContext, name: str, f: EventFilter, kwargs: dict[str, Any]
) -> MetricResult:
    """Run one metric on one match, memoised per (metric, filter, options)."""
    if METRICS[name].needs_team and not f.team:
        raise ToolError(f"Metric {name!r} needs a team.")
    match_id = f.match_id
    assert match_id is not None
    options = tuple(sorted((k, v) for k, v in kwargs.items() if k != "grid"))
    key = json.dumps([name, f.as_dict(), options], sort_keys=True, default=str)
    return ctx.memo(key, lambda: METRICS[name].fn(ctx.events(match_id), f, **kwargs))


def _values(ctx: ToolContext, name: str, r: MetricResult, by: str | None) -> dict[str, Any]:
    per_player = by == "player" or name == "pass_network"
    return dict(_common_names(dict(r.values), ctx.display_names(), keys_are_players=per_player))


def compute_metric(ctx: ToolContext, p: ComputeMetricIn) -> ToolOutput:
    kwargs, per_player = _player_kwargs(ctx, p.name, p)
    r = _run_metric(ctx, p.name, _filter(ctx, p), kwargs)
    if per_player:
        r = by_player(r, ctx.events(p.match_id))
    details, truncated = cap_lists(_jsonable(r.details))
    values = _values(ctx, p.name, r, "player" if per_player else p.by)
    result: dict[str, Any] = {
        "metric": p.name,
        "values": values,
        "unit": r.unit,
        "details": _common_names(details, ctx.display_names()),
    }
    if p.name in TOURNAMENT_METRICS and (lead := leader(p.name, values)):
        result["leader"] = lead
    if truncated:
        result["truncated"] = truncated
    return ToolOutput(
        {
            "result": result,
            "provenance": ctx.provenance(
                "compute_metric", p.model_dump(), r.event_ids, filters=r.filters
            ),
        }
    )


COMPARABLE = sorted(TOURNAMENT_METRICS | {"set_pieces"})


def compare_metric(ctx: ToolContext, p: CompareMetricIn) -> ToolOutput:
    """One metric for two sides (windows, teams, players or matches) and the differences,
    computed in code so the LLM never subtracts."""
    if p.name not in COMPARABLE:
        raise ToolError(f"compare_metric works on single-number metrics: {COMPARABLE}.")
    kwargs = _metric_kwargs(ctx, p.name, p)
    sides: dict[str, dict[str, Any]] = {}
    ids: list[str] = []
    unit = ""
    for key, side in (("a", p.a), ("b", p.b)):
        f = _filter(ctx, side)
        r = _run_metric(ctx, p.name, f, kwargs)
        values = _values(ctx, p.name, r, p.by)
        minutes = window_minutes(ctx.events(side.match_id), f)
        sides[key] = {
            "label": side.label or key,
            "filters": _common_names(_jsonable(r.filters), ctx.display_names()),
            "values": values,
            "window_minutes": minutes,
        }
        if p.name in SUMMED:
            sides[key]["per_90"] = per_90(values, minutes)
        ids += r.event_ids
        unit = r.unit
    result: dict[str, Any] = {
        "metric": p.name,
        "unit": unit,
        "a": sides["a"],
        "b": sides["b"],
        "differences": differences(sides["a"]["values"], sides["b"]["values"]),
        "note": "b_minus_a = b - a; pct_change is relative to a.",
    }
    la, lb = sides["a"]["window_minutes"], sides["b"]["window_minutes"]
    if p.name in SUMMED and la and lb and abs(la - lb) > 0.1 * max(la, lb):
        result["caution"] = (
            f"The windows differ in length (a {la} min, b {lb} min), so raw counts are not "
            "comparable: use per_90, or a rate metric such as ppda for pressing intensity."
        )
    if p.name == "ppda":
        result["reading"] = (
            "Lower PPDA = more intense press: a negative b_minus_a means b pressed more."
        )
    return ToolOutput(
        {"result": result, "provenance": ctx.provenance("compare_metric", p.model_dump(), ids)}
    )


# Units for metrics pooled from another metric's results (whose unit is the base's).
UNITS = {"pass_completion": "%", "box_entries_per_possession": "box entries per possession"}

AGGREGATION = {
    "ppda": "pooled: total opponent passes / total defensive actions",
    "pass_completion": "pooled: total completed / total attempted passes",
    "counterpress_regains": "pooled: total regains / total open-play losses",
    "possession_share": "mean of per-match possession shares",
    "box_entries_per_possession": "pooled: total box entries / total possessions",
}


def _appearances(ctx: ToolContext, match_ids: list[int]) -> dict[str, int]:
    """Matches each player played among `match_ids` (from the lineups)."""
    marks = ", ".join("?" * len(match_ids))
    sql = (
        "SELECT player, count(DISTINCT match_id) FROM lineups "
        f"WHERE played AND match_id IN ({marks}) GROUP BY player"
    )
    return {str(p): int(n) for p, n in ctx.db.con.execute(sql, match_ids).fetchall()}


def tournament_metric(ctx: ToolContext, p: TournamentMetricIn) -> ToolOutput:
    """A metric over many matches (all of WC 2022, a stage, or one team's), ranked by team,
    or by player with by='player'."""
    kwargs, per_player = _player_kwargs(ctx, p.name, p)
    base = COMPUTED_FROM.get(p.name, p.name)
    df = ctx.db.matches()
    if p.stage:
        df = df.filter(pl.col("stage") == p.stage)
    team = ctx.resolve_team(p.team, None)
    if team:
        df = df.filter((pl.col("home_team") == team) | (pl.col("away_team") == team))
    player = ctx.resolve_player(p.player, None)
    played: dict[int, str] = {}
    if player:  # only the matches the player played in, for the player's team
        played = {
            int(m): str(t)
            for m, t in ctx.db.con.execute(
                "SELECT match_id, team FROM lineups WHERE player = ? AND played", [player]
            ).fetchall()
        }
    results: list[MetricResult] = []
    ids: list[str] = []
    match_ids: list[int] = []
    team_of: dict[str, str] = {}
    for mid in df["match_id"].to_list():
        if player and mid not in played:
            continue
        f = EventFilter(
            mid, played.get(mid, team), player, p.period, p.minute_from, p.minute_to, p.zone
        )
        r = _run_metric(ctx, base, f, kwargs)
        if per_player:
            r = by_player(r, ctx.events(mid))
            team_of |= {x["player"]: x["team"] for x in r.details["players"]}
        results.append(r)
        ids += r.event_ids
        match_ids.append(mid)
    if not results:
        raise ToolError("No match fits these filters. Check the team, player or stage.")
    ranked_by = "player" if per_player or p.by == "player" or player else "team"
    apps = _appearances(ctx, match_ids) if per_player or p.by == "player" else None
    rows = tournament_table(p.name, results, apps)
    names = ctx.display_names()
    for row in rows:  # one player's rows are keyed by the player, not their team
        if per_player and row["key"] in team_of:
            row["team"] = team_of[row["key"]]
        row["key"] = names.get(player, player) if player else names.get(row["key"], row["key"])
    result: dict[str, Any] = {
        "metric": p.name,
        "unit": UNITS.get(p.name, results[0].unit),
        "ranked_by": ranked_by,
        "matches_counted": len(match_ids),
        "aggregation": AGGREGATION.get(p.name, "sum over matches; per_match = total / matches"),
        "ranking": rows[: p.limit],
        "rows_total": len(rows),
        "rank_order": "rank 1 = lowest PPDA (most intense press)"
        if p.name == "ppda"
        else "rank 1 = highest value",
    }
    return ToolOutput(
        {
            "result": result,
            "provenance": ctx.provenance(
                "tournament_metric", p.model_dump(), ids, match_ids=match_ids
            ),
        }
    )


def query_events(ctx: ToolContext, p: QuerySpec) -> ToolOutput:
    spec = p.model_copy(
        update={
            "team": ctx.resolve_team(p.team, p.match_id),
            "player": ctx.resolve_player(p.player, p.match_id),
        }
    )
    if spec.match_id is not None:
        ctx.match(spec.match_id)
    select_sql, count_sql, params = compile_query(spec)
    total = int(ctx.db.con.execute(count_sql, params).fetchall()[0][0])
    rows_df = ctx.db.frame(select_sql, [*params, spec.limit, spec.offset])
    rows = _common_names(_jsonable(rows_df.to_dicts()), ctx.display_names())
    more = spec.offset + len(rows) < total
    result: dict[str, Any] = {"rows": rows, "returned": len(rows), "total_matching": total}
    if more:
        result["next_offset"] = spec.offset + len(rows)
    return ToolOutput(
        {
            "result": result,
            "provenance": ctx.provenance(
                "query_events",
                p.model_dump(),
                [r["id"] for r in rows],
                row_count=len(rows),
                total_matching=total,
            ),
        }
    )


def make_chart(ctx: ToolContext, p: MakeChartIn) -> ToolOutput:
    from faa.viz import charts

    f = _filter(ctx, p)
    ev = ctx.events(p.match_id)
    if p.chart in ("pass_network", "pressure_heatmap") and f.team is None:
        raise ToolError(f"Chart {p.chart!r} needs a team.")
    if p.chart == "shot_map":
        c = charts.shot_map(ev, f)
    elif p.chart == "xg_timeline":
        c = charts.xg_timeline(ev, f)
    elif p.chart == "pass_network":
        c = charts.pass_network_chart(ev, f)
    elif p.chart == "pressure_heatmap":
        c = charts.pressure_heatmap(ev, f)
    elif p.chart == "xt_pass_map":
        if ctx.grid is None:
            raise ToolError("xT grid not available: run `uv run faa xt fit`.")
        c = charts.xt_pass_map(ev, f, ctx.grid, top_n=p.top_n or 10)
    else:
        c = charts.set_piece_map(ev, f, kind=p.kind or "corner")
    ctx.charts_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(json.dumps(p.model_dump(), sort_keys=True).encode()).hexdigest()[:10]
    path = ctx.charts_dir / f"{p.chart}_{p.match_id}_{key}.png"
    path.write_bytes(c.png)
    data, truncated = cap_lists(_common_names(_jsonable(c.data), ctx.display_names()))
    result: dict[str, Any] = {
        "chart": c.chart,
        "title": c.title,
        "image_ref": str(path),
        "data": data,
    }
    if truncated:
        result["truncated"] = truncated
    return ToolOutput(
        {"result": result, "provenance": ctx.provenance("make_chart", p.model_dump(), c.event_ids)},
        png=c.png,
    )


def get_events(ctx: ToolContext, p: GetEventsIn) -> ToolOutput:
    if bool(p.event_ids) == bool(p.handle):
        raise ToolError("Pass exactly one of event_ids or handle.")
    if p.handle:
        if p.handle not in ctx.handles:
            raise ToolError(f"Unknown or expired handle {p.handle!r}.")
        all_ids = ctx.handles[p.handle]
        wanted = all_ids[p.offset : p.offset + MAX_GET_EVENTS]
    else:
        all_ids = wanted = list(dict.fromkeys(p.event_ids or []))
    cols = (
        "id, match_id, period, minute, second, type, team, player, position, "
        "location_x, location_y, end_x, end_y, outcome, play_pattern, details"
    )
    rows = (
        ctx.db.frame(
            f"SELECT {cols} FROM events WHERE id IN ({', '.join('?' for _ in wanted)})", wanted
        ).to_dicts()
        if wanted
        else []
    )
    for r in rows:
        r["details"] = json.loads(r["details"]) if r["details"] else None
    found = {r["id"] for r in rows}
    result: dict[str, Any] = {
        "events": _common_names(_jsonable(rows), ctx.display_names()),
        "returned": len(rows),
        "missing": [i for i in wanted if i not in found],
    }
    if p.handle and p.offset + len(wanted) < len(all_ids):
        result["next_offset"] = p.offset + len(wanted)
    return ToolOutput(
        {
            "result": result,
            "provenance": ctx.provenance(
                "get_events", p.model_dump(), list(found), row_count=len(rows)
            ),
        }
    )


# --- registry ------------------------------------------------------------------------


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    fn: Callable[[ToolContext, Any], ToolOutput]

    def input_schema(self) -> dict[str, Any]:
        return self.input_model.model_json_schema()


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            "list_matches",
            "List FIFA World Cup 2022 matches with IDs, date, stage, teams and score. Filter by "
            "team, stage or date.",
            ListMatchesIn,
            list_matches,
        ),
        Tool(
            "get_match_summary",
            "Score, goals (scorer, minute, penalty or own goal), scorers per team, stage, "
            "lineups (common names) and headline stats (shots, on target, goals, our xG and "
            "StatsBomb xG, possession, pass completion) for one match.",
            MatchSummaryIn,
            get_match_summary,
        ),
        Tool(
            "list_metrics",
            "The metrics compute_metric can calculate, with their options and filters.",
            ListMetricsIn,
            list_metrics,
        ),
        Tool(
            "compute_metric",
            "Compute one metric for a match, optionally for a team, player, period, minute window"
            " (elapsed minutes, end exclusive) or zone. Returns values per team, or per player "
            "with by='player', details and the event IDs used.",
            ComputeMetricIn,
            compute_metric,
        ),
        Tool(
            "compare_metric",
            "Compare one metric between two sides: two minute windows, periods, teams, players"
            " or matches. Returns both values and the differences (b - a, % change) computed "
            "in code. Use it for any 'how much more' or 'did it drop' question.",
            CompareMetricIn,
            compare_metric,
        ),
        Tool(
            "tournament_metric",
            "A metric across many WC 2022 matches (all, one stage, one team's or one player's),"
            " ranked by team, or by player with by='player' (shots, goals, xG, passes, "
            "pressures, high turnovers, box entries, xT), each player's per-match average over"
            " the matches they played. Ratios such as PPDA are pooled from counts.",
            TournamentMetricIn,
            tournament_metric,
        ),
        Tool(
            "query_events",
            "Find events matching a structured filter (no SQL). Returns up to 200 rows per call "
            "with event IDs; page with offset.",
            QuerySpec,
            query_events,
        ),
        Tool(
            "make_chart",
            "Render a chart (shot map, xG race, pass network, pressure heatmap, xT move map, "
            "set-piece map). Returns an image reference and the exact data drawn.",
            MakeChartIn,
            make_chart,
        ),
        Tool(
            "get_events",
            "Fetch full StatsBomb events by ID (evidence for a claim), or page through an "
            "event_ids_handle.",
            GetEventsIn,
            get_events,
        ),
    ]
}


def call_tool(ctx: ToolContext, name: str, arguments: dict[str, Any] | None) -> ToolOutput:
    """Validate and run a tool. Bad input raises ToolError with a readable message."""
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(f"Unknown tool {name!r}; available: {list(TOOLS)}")
    try:
        params = tool.input_model.model_validate(arguments or {})
    except ValidationError as e:
        problems = "; ".join(
            f"{'.'.join(map(str, err['loc'])) or 'input'}: {err['msg']}" for err in e.errors()
        )
        raise ToolError(f"Invalid arguments for {name}: {problems}") from e
    return tool.fn(ctx, params)
