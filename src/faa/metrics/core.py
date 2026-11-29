"""Shared building blocks for metrics: filters, zones, results and event enrichment.

Every metric is a pure function: (events frame, filter) -> MetricResult. Frames use the
`events` table columns (docs/DATA_DICTIONARY.md). Coordinates are in the acting team's
frame, attacking towards x = 120.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import polars as pl

PITCH_LENGTH, PITCH_WIDTH = 120.0, 80.0

Zone = Literal["defensive_third", "middle_third", "final_third", "own_half", "opp_half", "box"]

# Zones in the acting team's frame (x towards the opponent's goal at 120).
ZONES: dict[str, pl.Expr] = {
    "defensive_third": pl.col("location_x") < 40,
    "middle_third": (pl.col("location_x") >= 40) & (pl.col("location_x") < 80),
    "final_third": pl.col("location_x") >= 80,
    "own_half": pl.col("location_x") < 60,
    "opp_half": pl.col("location_x") >= 60,
    "box": (pl.col("location_x") >= 102) & pl.col("location_y").is_between(18, 62),
}


@dataclass(frozen=True)
class EventFilter:
    """Which events a metric looks at. `minute_from` is inclusive, `minute_to` exclusive,
    so 0-30 means minutes 0..29 ("the first 30 minutes"). Shootouts are always excluded."""

    match_id: int | None = None
    team: str | None = None
    player: str | None = None
    period: int | None = None
    minute_from: int | None = None
    minute_to: int | None = None
    zone: Zone | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


def apply_filter(
    events: pl.DataFrame, f: EventFilter, *, team_column: str = "team"
) -> pl.DataFrame:
    """Rows of `events` matching `f`. `team_column` lets a metric filter on another
    column (e.g. "possession_team")."""
    out = events.filter(pl.col("period") < 5)
    if f.match_id is not None:
        out = out.filter(pl.col("match_id") == f.match_id)
    if f.team is not None:
        out = out.filter(pl.col(team_column) == f.team)
    if f.player is not None:
        out = out.filter(pl.col("player") == f.player)
    if f.period is not None:
        out = out.filter(pl.col("period") == f.period)
    if f.minute_from is not None:
        out = out.filter(pl.col("minute") >= f.minute_from)
    if f.minute_to is not None:
        out = out.filter(pl.col("minute") < f.minute_to)
    if f.zone is not None:
        out = out.filter(ZONES[f.zone])
    return out


def without_team(f: EventFilter) -> EventFilter:
    """The same filter for both teams (used when a metric compares the two sides)."""
    return EventFilter(f.match_id, None, None, f.period, f.minute_from, f.minute_to, f.zone)


@dataclass(frozen=True)
class MetricResult:
    """A metric's values plus the provenance behind them (CLAUDE.md rule 2).

    `values` maps a key (usually a team, sometimes a player) to the number. `event_ids`
    are the StatsBomb event UUIDs the number was computed from.
    """

    metric: str
    values: Mapping[str, float | int | None]
    unit: str
    filters: dict[str, Any]
    event_ids: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def n_events(self) -> int:
        return len(self.event_ids)

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "n_events": self.n_events}


def _json(path: str, dtype: Any = pl.String) -> pl.Expr:
    return pl.col("details").str.json_path_match(path).cast(dtype)


def enrich(events: pl.DataFrame) -> pl.DataFrame:
    """Add the type-specific attributes metrics need as plain columns (from `details`).
    Idempotent: columns already present are left alone."""
    wanted = {
        "pass_type": _json("$.pass.type.name"),
        "pass_recipient": _json("$.pass.recipient.name"),
        "pass_recipient_id": _json("$.pass.recipient.id", pl.Int64),
        "pass_technique": _json("$.pass.technique.name"),
        "pass_length": _json("$.pass.length", pl.Float64),
        "pass_height": _json("$.pass.height.name"),
        "pass_cross": _json("$.pass.cross") == "true",
        "duel_type": _json("$.duel.type.name"),
        "shot_type": _json("$.shot.type.name"),
        "statsbomb_xg": _json("$.shot.statsbomb_xg", pl.Float64),
        "substitution_replacement": _json("$.substitution.replacement.name"),
    }
    missing = {k: v for k, v in wanted.items() if k not in events.columns}
    if not missing or "details" not in events.columns:
        return events
    return events.with_columns(**missing)


def ids(frame: pl.DataFrame) -> list[str]:
    return [str(x) for x in frame["id"].to_list()]


def teams_of(events: pl.DataFrame) -> list[str]:
    """Teams appearing in the frame, in first-appearance order."""
    return list(dict.fromkeys(str(t) for t in events["team"].to_list()))
