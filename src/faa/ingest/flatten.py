"""Flatten StatsBomb JSON records into table rows (pure functions, no I/O).

Coordinates stay as StatsBomb gives them: every event location is in the acting
team's frame, attacking towards x=120 (see docs/DATA_DICTIONARY.md).
"""

from __future__ import annotations

import json
from typing import Any

# Event keys that become their own columns. Everything else (the type-specific
# object, e.g. "pass" or "shot") is kept losslessly in the `details` JSON column.
CORE_KEYS = frozenset(
    {
        "id",
        "index",
        "period",
        "timestamp",
        "minute",
        "second",
        "type",
        "possession",
        "possession_team",
        "play_pattern",
        "team",
        "player",
        "position",
        "location",
        "duration",
        "related_events",
        "under_pressure",
        "counterpress",
        "off_camera",
        "out",
    }
)

# Type names whose detail object is not simply the snake-cased name.
_TYPE_KEY_OVERRIDES = {
    "Goal Keeper": "goalkeeper",
    "Starting XI": "tactics",
    "Tactical Shift": "tactics",
}


def type_key(type_name: str) -> str:
    """The JSON key holding an event type's attributes ("Ball Receipt*" -> "ball_receipt")."""
    if type_name in _TYPE_KEY_OVERRIDES:
        return _TYPE_KEY_OVERRIDES[type_name]
    return type_name.lower().replace("*", "").replace("/", "_").replace(" ", "_")


def period_seconds(timestamp: str) -> float:
    """Seconds since the start of the period, from "HH:MM:SS.mmm"."""
    h, m, s = timestamp.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _name(obj: Any) -> str | None:
    return obj.get("name") if isinstance(obj, dict) else None


def _xy(loc: list[float] | None) -> tuple[float | None, float | None, float | None]:
    if not loc:
        return None, None, None
    return float(loc[0]), float(loc[1]), float(loc[2]) if len(loc) > 2 else None


def event_row(match_id: int, e: dict[str, Any]) -> dict[str, Any]:
    details = {k: v for k, v in e.items() if k not in CORE_KEYS}
    sub = details.get(type_key(e["type"]["name"]))
    sub = sub if isinstance(sub, dict) else {}
    x, y, _ = _xy(e.get("location"))
    end_x, end_y, end_z = _xy(sub.get("end_location"))
    player, position = e.get("player") or {}, e.get("position") or {}
    return {
        "match_id": match_id,
        "id": e["id"],
        "index": e["index"],
        "period": e["period"],
        "timestamp": e["timestamp"],
        "period_seconds": period_seconds(e["timestamp"]),
        "minute": e["minute"],
        "second": e["second"],
        "type": e["type"]["name"],
        "possession": e["possession"],
        "possession_team_id": e["possession_team"]["id"],
        "possession_team": e["possession_team"]["name"],
        "play_pattern": e["play_pattern"]["name"],
        "team_id": e["team"]["id"],
        "team": e["team"]["name"],
        "player_id": player.get("id"),
        "player": player.get("name"),
        "position": position.get("name"),
        "location_x": x,
        "location_y": y,
        "end_x": end_x,
        "end_y": end_y,
        "end_z": end_z,
        "duration": e.get("duration"),
        "outcome": _name(sub.get("outcome")),
        "body_part": _name(sub.get("body_part")),
        "under_pressure": bool(e.get("under_pressure", False)),
        "counterpress": bool(e.get("counterpress", False)),
        "off_camera": bool(e.get("off_camera", False)),
        "out": bool(e.get("out", False)),
        "related_events": list(e.get("related_events", [])),
        "details": json.dumps(details, ensure_ascii=False) if details else None,
    }


def match_row(m: dict[str, Any]) -> dict[str, Any]:
    return {
        "match_id": m["match_id"],
        "competition_id": m["competition"]["competition_id"],
        "competition": m["competition"]["competition_name"],
        "season_id": m["season"]["season_id"],
        "season": m["season"]["season_name"],
        "match_date": m["match_date"],
        "kick_off": m.get("kick_off"),
        "stage": m["competition_stage"]["name"],
        "match_week": m.get("match_week"),
        "home_team_id": m["home_team"]["home_team_id"],
        "home_team": m["home_team"]["home_team_name"],
        "away_team_id": m["away_team"]["away_team_id"],
        "away_team": m["away_team"]["away_team_name"],
        "home_score": m.get("home_score"),
        "away_score": m.get("away_score"),
        "stadium": _name(m.get("stadium")),
        "referee": _name(m.get("referee")),
        "has_360": m.get("match_status_360") == "available",
        "data_version": (m.get("metadata") or {}).get("data_version"),
        "last_updated": m.get("last_updated"),
    }


def competition_row(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "competition_id": c["competition_id"],
        "season_id": c["season_id"],
        "competition": c["competition_name"],
        "season": c["season_name"],
        "country": c.get("country_name"),
        "gender": c.get("competition_gender"),
        "youth": bool(c.get("competition_youth", False)),
        "international": bool(c.get("competition_international", False)),
        "has_360": c.get("match_available_360") is not None,
    }


def lineup_rows(match_id: int, lineups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for team in lineups:
        for p in team["lineup"]:
            positions = p.get("positions", [])
            rows.append(
                {
                    "match_id": match_id,
                    "team_id": team["team_id"],
                    "team": team["team_name"],
                    "player_id": p["player_id"],
                    "player": p["player_name"],
                    "nickname": p.get("player_nickname"),
                    "jersey_number": p.get("jersey_number"),
                    "country": _name(p.get("country")),
                    "started": any(pos.get("start_reason") == "Starting XI" for pos in positions),
                    "played": bool(positions),
                    "positions": json.dumps(positions, ensure_ascii=False),
                    "cards": json.dumps(p.get("cards", []), ensure_ascii=False),
                }
            )
    return rows


def freeze_frame_rows(match_id: int, frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per player visible in a 360 frame (event_id = the event it belongs to)."""
    return [
        {
            "match_id": match_id,
            "event_id": f["event_uuid"],
            "teammate": p["teammate"],
            "actor": p["actor"],
            "keeper": p["keeper"],
            "x": float(p["location"][0]),
            "y": float(p["location"][1]),
        }
        for f in frames
        for p in f["freeze_frame"]
    ]


def visible_area_rows(match_id: int, frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The camera's visible-area polygon per 360 frame, as flat [x1, y1, x2, y2, ...]."""
    return [
        {"match_id": match_id, "event_id": f["event_uuid"], "visible_area": list(f["visible_area"])}
        for f in frames
    ]
