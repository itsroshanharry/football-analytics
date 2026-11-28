"""Validation of the StatsBomb JSON fields we depend on. Fails loudly.

Models allow extra fields (StatsBomb adds attributes over time) but require every
field our flattening and metrics read, with the right types.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError


class _In(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)


class Named(_In):
    id: int
    name: str


class EventIn(_In):
    id: str
    index: int
    period: int = Field(ge=1, le=5)  # 5 = penalty shootout
    timestamp: str
    minute: int = Field(ge=0)
    second: int = Field(ge=0, le=59)
    type: Named
    possession: int
    possession_team: Named
    play_pattern: Named
    team: Named
    player: Named | None = None
    position: Named | None = None
    location: list[float] | None = Field(default=None, min_length=2, max_length=3)
    duration: float | None = None
    related_events: list[str] = []
    under_pressure: bool = False
    counterpress: bool = False
    off_camera: bool = False
    out: bool = False


class _Comp(_In):
    competition_id: int
    competition_name: str


class _Season(_In):
    season_id: int
    season_name: str


class _Home(_In):
    home_team_id: int
    home_team_name: str


class _Away(_In):
    away_team_id: int
    away_team_name: str


class MatchIn(_In):
    match_id: int
    match_date: str
    kick_off: str | None = None
    competition: _Comp
    season: _Season
    home_team: _Home
    away_team: _Away
    home_score: int | None
    away_score: int | None
    competition_stage: Named
    match_week: int | None = None
    match_status_360: str | None = None


class _Position(_In):
    position_id: int
    position: str
    start_reason: str | None = None


class _Player(_In):
    player_id: int
    player_name: str
    player_nickname: str | None = None
    jersey_number: int | None = None
    positions: list[_Position] = []


class LineupIn(_In):
    team_id: int
    team_name: str
    lineup: list[_Player]


class _FramePlayer(_In):
    teammate: bool
    actor: bool
    keeper: bool
    location: list[float] = Field(min_length=2, max_length=2)


class FrameIn(_In):
    event_uuid: str
    visible_area: list[float] = []
    freeze_frame: list[_FramePlayer]


class IngestValidationError(ValueError):
    """StatsBomb JSON did not have the structure we rely on."""


_ADAPTERS: dict[type[_In], TypeAdapter[list[Any]]] = {}


def validate(model: type[_In], items: list[dict[str, Any]], what: str) -> None:
    """Validate a list of raw records against `model`, naming the source on failure."""
    adapter = _ADAPTERS.setdefault(model, TypeAdapter(list[model]))  # type: ignore[valid-type]
    try:
        adapter.validate_python(items)
    except ValidationError as e:
        raise IngestValidationError(f"{what}: unexpected structure\n{e}") from e
