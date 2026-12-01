"""Moment replays: the build-up is the attacking team's on-ball events in the key
event's possession, in order, capped (faa.api.moments)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from faa.agent.tool_backend import InProcessTools
from faa.api.app import Services, create_app
from faa.api.moments import MAX_BUILD_UP, build_sequence
from faa.llm.fake import ScriptedLLMClient
from faa.tools.context import ToolContext


def ev(i: int, typ: str, team: str = "A", possession: int = 7, **kw: object) -> dict:
    base = {"index": i, "type": typ, "team": team, "possession": possession, "player": f"p{i}",
            "location_x": 10.0 * i, "location_y": 40.0, "end_x": 10.0 * i + 5, "end_y": 41.0,
            "outcome": None, "minute": 35}  # fmt: skip
    return {**base, **kw}


def test_build_up_is_this_possessions_on_ball_events() -> None:
    events = [
        ev(1, "Pass", possession=6),  # an earlier possession
        ev(2, "Pass"),
        ev(3, "Pressure", team="B"),  # the other team, not on the ball
        ev(4, "Ball Receipt*"),  # not an on-ball action we animate
        ev(5, "Carry"),
        ev(6, "Shot", outcome="Goal", end_x=120.0, end_y=38.0),
        ev(7, "Goal Keeper", team="B"),
    ]
    seq = build_sequence(events, events[5], [{"x": 119, "y": 40, "teammate": False}])
    assert [s["type"] for s in seq["steps"]] == ["Pass", "Carry", "Shot"]
    assert seq["steps"][-1]["end_x"] == 120.0 and seq["steps"][-1]["clock_minute"] == 36
    assert seq["frame"] == [{"x": 119, "y": 40, "teammate": False}]


def test_build_up_is_capped() -> None:
    events = [ev(i, "Pass") for i in range(40)] + [ev(40, "Shot", outcome="Goal")]
    assert len(build_sequence(events, events[-1], [])["steps"]) == MAX_BUILD_UP


def test_moments_endpoint_on_a_database_without_them(ctx: ToolContext, tmp_path: Path) -> None:
    services = Services(ctx, InProcessTools(ctx), lambda: ScriptedLLMClient([]), tmp_path)
    with TestClient(create_app(services, ui_dir=None)) as c:
        body = c.get("/api/moments").json()
    assert body == {"moments": [], "source": "Data: StatsBomb"}
