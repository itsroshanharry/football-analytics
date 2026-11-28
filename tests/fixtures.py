"""Hand-made StatsBomb-shaped records for tests.

Never copy real StatsBomb files into the repo (licence §1.2.1): fixtures are small,
invented and only mimic the JSON structure. Names and IDs are fictional.
"""

from __future__ import annotations

from typing import Any

HOME = {"id": 1, "name": "Northland"}
AWAY = {"id": 2, "name": "Southland"}


def event(
    index: int,
    type_name: str,
    *,
    team: dict[str, Any] = HOME,
    period: int = 1,
    minute: int = 0,
    second: int = 0,
    location: list[float] | None = None,
    player_id: int | None = 10,
    possession: int = 1,
    play_pattern: str = "Regular Play",
    eid: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    e: dict[str, Any] = {
        "id": eid or f"ev-{index:04d}",
        "index": index,
        "period": period,
        "timestamp": f"00:{minute:02d}:{second:02d}.000",
        "minute": minute,
        "second": second,
        "type": {"id": 0, "name": type_name},
        "possession": possession,
        "possession_team": team,
        "play_pattern": {"id": 1, "name": play_pattern},
        "team": team,
    }
    if player_id is not None:
        e["player"] = {"id": player_id, "name": f"Player {player_id}"}
        e["position"] = {"id": 23, "name": "Center Forward"}
    if location is not None:
        e["location"] = location
    e.update(extra)
    return e


def shot(
    index: int,
    location: list[float],
    *,
    outcome: str = "Off T",
    xg: float = 0.1,
    body_part: str = "Right Foot",
    shot_type: str = "Open Play",
    freeze_frame: list[dict[str, Any]] | None = None,
    key_pass_id: str | None = None,
    period: int = 1,
    **shot_extra: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "statsbomb_xg": xg,
        "end_location": [120.0, 40.0, 1.0],
        "outcome": {"id": 0, "name": outcome},
        "body_part": {"id": 0, "name": body_part},
        "type": {"id": 0, "name": shot_type},
        "technique": {"id": 0, "name": "Normal"},
        **shot_extra,
    }
    if freeze_frame is not None:
        body["freeze_frame"] = freeze_frame
    if key_pass_id:
        body["key_pass_id"] = key_pass_id
    return event(index, "Shot", location=location, period=period, shot=body)


def ff_player(
    x: float, y: float, *, teammate: bool = False, keeper: bool = False
) -> dict[str, Any]:
    pos = "Goalkeeper" if keeper else "Center Back"
    return {
        "location": [x, y],
        "player": {"id": 99, "name": "Someone"},
        "position": {"id": 1 if keeper else 3, "name": pos},
        "teammate": teammate,
    }


def match(match_id: int = 1001, has_360: bool = True) -> dict[str, Any]:
    return {
        "match_id": match_id,
        "match_date": "2022-11-20",
        "kick_off": "17:00:00.000",
        "competition": {"competition_id": 43, "competition_name": "FIFA World Cup"},
        "season": {"season_id": 106, "season_name": "2022"},
        "home_team": {"home_team_id": 1, "home_team_name": "Northland"},
        "away_team": {"away_team_id": 2, "away_team_name": "Southland"},
        "home_score": 1,
        "away_score": 0,
        "competition_stage": {"id": 1, "name": "Group Stage"},
        "match_week": 1,
        "match_status_360": "available" if has_360 else "scheduled",
        "stadium": {"id": 5, "name": "Test Arena"},
        "metadata": {"data_version": "1.1.0"},
    }


def lineups() -> list[dict[str, Any]]:
    return [
        {
            "team_id": 1,
            "team_name": "Northland",
            "lineup": [
                {
                    "player_id": 10,
                    "player_name": "Player 10",
                    "player_nickname": None,
                    "jersey_number": 9,
                    "country": {"id": 1, "name": "Northland"},
                    "cards": [],
                    "positions": [
                        {
                            "position_id": 23,
                            "position": "Center Forward",
                            "start_reason": "Starting XI",
                        }
                    ],
                },
                {
                    "player_id": 11,
                    "player_name": "Player 11",
                    "jersey_number": 12,
                    "cards": [],
                    "positions": [],
                },
            ],
        }
    ]
