"""Great moments of WC 2022, replayed from StatsBomb event data (not video).

Each moment is a key event (a goal, a save) found by a spec, plus the build-up: the
attacking team's on-ball events in the same possession, and the players' positions at
the key event (the shot freeze-frame, or the 360 frame for penalties). The UI animates
these. Only the few events of each moment are served, on demand (ADR-003: no bulk data).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from faa.teams import kit_colors
from faa.tools.context import ToolContext

ON_BALL = ("Pass", "Carry", "Dribble", "Shot")
MAX_BUILD_UP = 14  # events shown before the key event


@dataclass(frozen=True)
class MomentSpec:
    id: str
    title: str
    teams: tuple[str, str]
    player: str  # a word in the player's name
    outcome: str  # shot outcome: Goal | Saved
    question: str  # what the "Ask about this" button asks the agent
    period: int | None = None
    minute_from: int = 0
    minute_to: int = 131
    pick: str = "first"  # first | last, if several shots fit


MOMENTS: list[MomentSpec] = [
    MomentSpec("final-winning-penalty", "Montiel's penalty wins the World Cup",
               ("Argentina", "France"), "Montiel", "Goal",
               "How did the final's penalty shootout go?", period=5),
    MomentSpec("final-di-maria", "Di María finishes a flowing team move",
               ("Argentina", "France"), "María", "Goal",
               "Which Argentina player added the most xT with progressive passes in the final?",
               minute_from=30, minute_to=40),
    MomentSpec("final-mbappe-volley", "Mbappé's volley: two goals in 97 seconds",
               ("Argentina", "France"), "Mbapp", "Goal",
               "How did France's xG change after the 75th minute of the final?",
               minute_from=80, minute_to=82),
    MomentSpec("final-martinez-save", "Emiliano Martínez denies Kolo Muani",
               ("Argentina", "France"), "Kolo", "Saved",
               "What were France's best chances in the final by xG?",
               minute_from=118, minute_to=125),
    MomentSpec("ksa-arg-dawsari", "Al Dawsari completes Saudi Arabia's comeback",
               ("Argentina", "Saudi Arabia"), "Dawsari", "Goal",
               "Who pressed more intensely in Argentina vs Saudi Arabia, by PPDA?"),
    MomentSpec("ger-jpn-asano", "Asano's winner stuns Germany",
               ("Germany", "Japan"), "Asano", "Goal",
               "Which team had more xG in Germany vs Japan?"),
    MomentSpec("bra-srb-richarlison", "Richarlison's scissor kick",
               ("Brazil", "Serbia"), "Richarlison", "Goal",
               "How many shots did Brazil have against Serbia?", pick="last"),
    MomentSpec("mor-por-en-nesyri", "En-Nesyri's header sends Morocco to the semi-finals",
               ("Morocco", "Portugal"), "Nesyri", "Goal",
               "How many shots did Morocco take in the first half against Portugal?"),
]  # fmt: skip
BY_ID = {m.id: m for m in MOMENTS}


def build_sequence(
    events: list[dict[str, Any]], key: dict[str, Any], frame: list[dict[str, Any]]
) -> dict[str, Any]:
    """Pure: the replay for one key event, from the match's events (dicts with the
    events table's columns), in the attacking team's frame (attacking x = 120)."""
    build_up = [
        e
        for e in events
        if e["possession"] == key["possession"]
        and e["team"] == key["team"]
        and e["type"] in ON_BALL
        and e["index"] <= key["index"]
        and e["location_x"] is not None
    ]
    build_up = sorted(build_up, key=lambda e: e["index"])[-MAX_BUILD_UP:]
    steps = [
        {
            "type": e["type"],
            "player": e.get("player_name") or e["player"],
            "x": e["location_x"],
            "y": e["location_y"],
            "end_x": e["end_x"] if e["end_x"] is not None else e["location_x"],
            "end_y": e["end_y"] if e["end_y"] is not None else e["location_y"],
            "outcome": e["outcome"],
            "clock_minute": e["minute"] + 1,
        }
        for e in build_up
    ]
    return {"steps": steps, "frame": frame}


def _frame(ctx: ToolContext, key: dict[str, Any]) -> list[dict[str, Any]]:
    """Positions at the key event: the shot freeze-frame (every non-penalty shot), else
    the 360 frame (penalties: shooter and keeper)."""
    details = json.loads(key["details"] or "{}")
    ff = (details.get("shot") or {}).get("freeze_frame")
    if ff:
        out = [
            {"x": p["location"][0], "y": p["location"][1], "teammate": bool(p["teammate"]),
             "keeper": (p.get("position") or {}).get("name") == "Goalkeeper"}
            for p in ff
        ]  # fmt: skip
        return [*out, {"x": key["location_x"], "y": key["location_y"], "teammate": True,
                       "keeper": False, "actor": True}]  # fmt: skip
    rows = ctx.db.con.execute(
        "SELECT x, y, teammate, keeper, actor FROM freeze_frames WHERE event_id = ?", [key["id"]]
    ).fetchall()
    return [
        {"x": x, "y": y, "teammate": bool(t), "keeper": bool(k), "actor": bool(a)}
        for x, y, t, k, a in rows
    ]


def _shootout_score(ctx: ToolContext, match_id: int) -> dict[str, int] | None:
    rows = ctx.db.con.execute(
        "SELECT team, count(*) FILTER (WHERE outcome = 'Goal') FROM events "
        "WHERE match_id = ? AND period = 5 AND type = 'Shot' GROUP BY team ORDER BY team",
        [match_id],
    ).fetchall()
    return {str(t): int(n) for t, n in rows} or None


def resolve(ctx: ToolContext, spec: MomentSpec) -> dict[str, Any] | None:
    """The moment's replay, or None if its key event isn't in this database."""
    match = next(
        (
            m
            for m in ctx.db.matches().to_dicts()
            if {m["home_team"], m["away_team"]} == set(spec.teams)
        ),
        None,
    )
    if match is None:
        return None
    ev = ctx.events(int(match["match_id"]))
    rows = [
        r
        for r in ev.to_dicts()
        if r["type"] == "Shot"
        and r["outcome"] == spec.outcome
        and spec.player.lower() in str(r["player"]).lower()
        and (spec.period is None or r["period"] == spec.period)
        and spec.minute_from <= r["minute"] < spec.minute_to
    ]
    if not rows:
        return None
    key = rows[-1] if spec.pick == "last" else rows[0]
    events = [{**r, "player_name": r.get("player_nickname")} for r in ev.to_dicts()]
    seq = build_sequence(events, key, _frame(ctx, key))
    opponent = match["away_team"] if key["team"] == match["home_team"] else match["home_team"]
    return {
        "id": spec.id,
        "title": spec.title,
        "question": spec.question,
        "match_id": int(match["match_id"]),
        "match": f"{match['home_team']} {match['home_score']}-{match['away_score']} "
        f"{match['away_team']}",
        "stage": match["stage"],
        "date": str(match["match_date"]),
        "stadium": match.get("stadium"),
        "period": key["period"],
        "team": key["team"],
        "home_team": match["home_team"],
        "away_team": match["away_team"],
        "home_score": match["home_score"],
        "away_score": match["away_score"],
        "opponent": opponent,
        "colors": kit_colors(key["team"], opponent),
        "player": key.get("player_nickname") or key["player"],
        "outcome": key["outcome"],
        "clock_minute": key["minute"] + 1,
        "shootout": _shootout_score(ctx, int(match["match_id"])) if key["period"] == 5 else None,
        **seq,
    }
