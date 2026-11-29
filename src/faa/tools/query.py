"""Structured event queries: a validated spec compiled to parameterised, read-only SQL.

The LLM never writes SQL (CLAUDE.md rule 3). It fills in a `QuerySpec`. Every
identifier in the generated SQL (columns, zones, ordering) comes from the fixed
whitelists below, and every value is a bound parameter, so nothing the model sends
reaches the SQL text.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

EVENT_TYPES = (
    "50/50",
    "Bad Behaviour",
    "Ball Receipt*",
    "Ball Recovery",
    "Block",
    "Carry",
    "Clearance",
    "Dispossessed",
    "Dribble",
    "Dribbled Past",
    "Duel",
    "Error",
    "Foul Committed",
    "Foul Won",
    "Goal Keeper",
    "Half End",
    "Half Start",
    "Injury Stoppage",
    "Interception",
    "Miscontrol",
    "Offside",
    "Own Goal Against",
    "Own Goal For",
    "Pass",
    "Player Off",
    "Player On",
    "Pressure",
    "Referee Ball-Drop",
    "Shield",
    "Shot",
    "Starting XI",
    "Substitution",
    "Tactical Shift",
)

# Column name -> SQL expression (fixed strings only). `e` = events, `s` = shots_enriched.
COLUMNS: dict[str, str] = {
    "id": "e.id",
    "match_id": "e.match_id",
    "period": "e.period",
    "minute": "e.minute",
    "second": "e.second",
    "type": "e.type",
    "team": "e.team",
    "player": "e.player",
    "position": "e.position",
    "location_x": "e.location_x",
    "location_y": "e.location_y",
    "end_x": "e.end_x",
    "end_y": "e.end_y",
    "outcome": "e.outcome",
    "body_part": "e.body_part",
    "play_pattern": "e.play_pattern",
    "under_pressure": "e.under_pressure",
    "possession": "e.possession",
    "xg": "s.xg",
    "statsbomb_xg": "CAST(json_extract_string(e.details, '$.shot.statsbomb_xg') AS DOUBLE)",
    "shot_type": "json_extract_string(e.details, '$.shot.type.name')",
    "pass_recipient": "json_extract_string(e.details, '$.pass.recipient.name')",
    "pass_type": "json_extract_string(e.details, '$.pass.type.name')",
}
DEFAULT_COLUMNS = (
    "id",
    "match_id",
    "period",
    "minute",
    "second",
    "type",
    "team",
    "player",
    "location_x",
    "location_y",
    "outcome",
)

Column = Literal[
    "id",
    "match_id",
    "period",
    "minute",
    "second",
    "type",
    "team",
    "player",
    "position",
    "location_x",
    "location_y",
    "end_x",
    "end_y",
    "outcome",
    "body_part",
    "play_pattern",
    "under_pressure",
    "possession",
    "xg",
    "statsbomb_xg",
    "shot_type",
    "pass_recipient",
    "pass_type",
]

# Same zones as faa.metrics.core.ZONES, in the acting team's frame.
ZONE_SQL: dict[str, str] = {
    "defensive_third": "e.location_x < 40",
    "middle_third": "e.location_x >= 40 AND e.location_x < 80",
    "final_third": "e.location_x >= 80",
    "own_half": "e.location_x < 60",
    "opp_half": "e.location_x >= 60",
    "box": "e.location_x >= 102 AND e.location_y BETWEEN 18 AND 62",
}

ORDER_SQL = {
    "time": "e.match_id, e.index",
    "xg_desc": "s.xg DESC NULLS LAST, e.match_id, e.index",
}

MAX_LIMIT = 200


class QuerySpec(BaseModel):
    """Filter events. All fields are optional except that results are capped."""

    model_config = ConfigDict(extra="forbid")

    match_id: int | None = Field(
        None, description="Match id (from list_matches). Omit for all matches."
    )
    event_types: list[str] | None = Field(
        None, description=f"Event types, e.g. ['Shot']. One of: {', '.join(EVENT_TYPES)}"
    )
    team: str | None = Field(None, description="Team name exactly as list_matches returns it")
    player: str | None = Field(
        None, description="Player full name or common name (e.g. 'Lionel Messi')"
    )
    period: int | None = Field(None, ge=1, le=4, description="1-2 normal time, 3-4 extra time")
    minute_from: int | None = Field(None, ge=0, le=130, description="Elapsed minute, inclusive")
    minute_to: int | None = Field(None, ge=0, le=131, description="Elapsed minute, exclusive")
    zone: (
        Literal["defensive_third", "middle_third", "final_third", "own_half", "opp_half", "box"]
        | None
    ) = Field(None, description="Pitch zone in the acting team's frame")
    outcome: str | None = Field(
        None, description="Exact StatsBomb outcome, e.g. 'Goal', 'Incomplete', 'Saved'"
    )
    completed: bool | None = Field(
        None, description="Passes only: true = completed (no outcome recorded)"
    )
    under_pressure: bool | None = None
    columns: list[Column] | None = Field(
        None, description="Columns to return (default: a standard set)"
    )
    order_by: Literal["time", "xg_desc"] = "time"
    limit: int = Field(50, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0)

    @field_validator("event_types")
    @classmethod
    def _known_types(cls, v: list[str] | None) -> list[str] | None:
        if v is not None:
            unknown = [t for t in v if t not in EVENT_TYPES]
            if unknown:
                raise ValueError(f"unknown event types {unknown}; valid: {list(EVENT_TYPES)}")
        return v


def compile_query(spec: QuerySpec) -> tuple[str, str, list[Any]]:
    """(select_sql, count_sql, params). `player` must already be resolved to a full name."""
    where = ["e.period < 5"]
    params: list[Any] = []
    if spec.match_id is not None:
        where.append("e.match_id = ?")
        params.append(spec.match_id)
    if spec.event_types:
        where.append(f"e.type IN ({', '.join('?' for _ in spec.event_types)})")
        params += spec.event_types
    for column, value in (
        ("team", spec.team),
        ("player", spec.player),
        ("period", spec.period),
        ("outcome", spec.outcome),
    ):
        if value is not None:
            where.append(f"e.{column} = ?")
            params.append(value)
    if spec.minute_from is not None:
        where.append("e.minute >= ?")
        params.append(spec.minute_from)
    if spec.minute_to is not None:
        where.append("e.minute < ?")
        params.append(spec.minute_to)
    if spec.zone is not None:
        where.append(f"({ZONE_SQL[spec.zone]})")
    if spec.completed is not None:
        where.append(
            "e.type = 'Pass' AND e.outcome IS " + ("NULL" if spec.completed else "NOT NULL")
        )
    if spec.under_pressure is not None:
        where.append("e.under_pressure = ?")
        params.append(spec.under_pressure)

    cols: list[str] = list(spec.columns or DEFAULT_COLUMNS)
    if "id" not in cols:
        cols = ["id", *cols]  # provenance needs the event ids
    select = ", ".join(f"{COLUMNS[c]} AS {c}" for c in cols)
    base = "FROM events e LEFT JOIN shots_enriched s ON s.shot_id = e.id WHERE " + " AND ".join(
        where
    )
    select_sql = f"SELECT {select} {base} ORDER BY {ORDER_SQL[spec.order_by]} LIMIT ? OFFSET ?"
    count_sql = f"SELECT count(*) {base}"
    return select_sql, count_sql, params
