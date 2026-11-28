"""Shot contexts: everything needed to compute xG features, kept as raw JSON.

One record per shot (penalty shootouts excluded) holds the shot event, its key pass,
the previous events in the same possession and its 360 frame. Features can then be
recomputed later without downloading the data again.
"""

from __future__ import annotations

import json
from typing import Any

from faa.ingest.flatten import period_seconds

N_PREVIOUS = 3


def _compact(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": e["type"]["name"],
        "team_id": e["team"]["id"],
        "period_seconds": period_seconds(e["timestamp"]),
        "location": e.get("location"),
    }


def shot_contexts(
    match: dict[str, Any],
    competition: dict[str, Any],
    events: list[dict[str, Any]],
    frames: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Shot context rows for one match (raw StatsBomb match, competition, events, 360)."""
    by_id = {e["id"]: e for e in events}
    frame_by_event = {f["event_uuid"]: f for f in frames}
    rows = []
    for i, e in enumerate(events):
        if e["type"]["name"] != "Shot" or e["period"] >= 5:
            continue
        shot = e["shot"]
        previous = [
            _compact(p)
            for p in events[max(0, i - 10) : i]
            if p["possession"] == e["possession"] and p["period"] == e["period"]
        ][-N_PREVIOUS:]
        frame = frame_by_event.get(e["id"])
        rows.append(
            {
                "shot_id": e["id"],
                "match_id": match["match_id"],
                "competition_id": competition["competition_id"],
                "season_id": competition["season_id"],
                "competition": competition["competition_name"],
                "season": competition["season_name"],
                "gender": competition.get("competition_gender"),
                "match_date": match["match_date"],
                "has_360": frame is not None,
                "period": e["period"],
                "minute": e["minute"],
                "team_id": e["team"]["id"],
                "player_id": (e.get("player") or {}).get("id"),
                "is_goal": (shot.get("outcome") or {}).get("name") == "Goal",
                "statsbomb_xg": shot.get("statsbomb_xg"),
                "shot_json": json.dumps({**e, "period_seconds": period_seconds(e["timestamp"])}),
                "key_pass_json": json.dumps(by_id[shot["key_pass_id"]])
                if shot.get("key_pass_id") in by_id
                else None,
                "previous_json": json.dumps(previous),
                "frame_360_json": json.dumps(frame) if frame else None,
            }
        )
    return rows
