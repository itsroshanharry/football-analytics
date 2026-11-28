import json

import pytest

from faa.ingest.flatten import (
    event_row,
    freeze_frame_rows,
    lineup_rows,
    match_row,
    period_seconds,
    type_key,
)
from faa.ingest.schema import EventIn, IngestValidationError, LineupIn, MatchIn, validate
from tests.fixtures import event, lineups, match, shot


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Pass", "pass"),
        ("Ball Receipt*", "ball_receipt"),
        ("50/50", "50_50"),
        ("Foul Committed", "foul_committed"),
        ("Goal Keeper", "goalkeeper"),
        ("Starting XI", "tactics"),
    ],
)
def test_type_key(name: str, key: str) -> None:
    assert type_key(name) == key


def test_period_seconds() -> None:
    assert period_seconds("00:04:40.798") == pytest.approx(280.798)
    assert period_seconds("01:00:00.000") == 3600


def test_event_row_pass() -> None:
    e = event(
        5,
        "Pass",
        location=[60.0, 40.0],
        under_pressure=True,
        related_events=["ev-0006"],
        **{
            "pass": {
                "end_location": [80.0, 30.0],
                "outcome": {"id": 9, "name": "Incomplete"},
                "body_part": {"id": 40, "name": "Right Foot"},
            }
        },
    )
    r = event_row(1001, e)
    assert (r["match_id"], r["id"], r["type"], r["team"]) == (1001, "ev-0005", "Pass", "Northland")
    assert (r["location_x"], r["location_y"], r["end_x"], r["end_y"], r["end_z"]) == (
        60.0,
        40.0,
        80.0,
        30.0,
        None,
    )
    assert (r["outcome"], r["body_part"], r["under_pressure"]) == ("Incomplete", "Right Foot", True)
    assert r["related_events"] == ["ev-0006"]
    assert json.loads(r["details"])["pass"]["end_location"] == [80.0, 30.0]


def test_event_row_shot_keeps_3d_end_and_details() -> None:
    r = event_row(1, shot(7, [110.0, 40.0], outcome="Goal", xg=0.4))
    assert (r["end_x"], r["end_z"], r["outcome"]) == (120.0, 1.0, "Goal")
    assert json.loads(r["details"])["shot"]["statsbomb_xg"] == 0.4


def test_event_row_without_player_or_location() -> None:
    r = event_row(1, event(0, "Half Start", player_id=None))
    assert r["player_id"] is None and r["location_x"] is None and r["details"] is None


def test_match_and_lineup_rows() -> None:
    m = match_row(match())
    assert (m["match_id"], m["stage"], m["has_360"], m["stadium"]) == (
        1001,
        "Group Stage",
        True,
        "Test Arena",
    )
    rows = lineup_rows(1001, lineups())
    assert [(r["player_id"], r["started"], r["played"]) for r in rows] == [
        (10, True, True),
        (11, False, False),
    ]


def test_freeze_frame_rows() -> None:
    frames = [
        {
            "event_uuid": "ev-0001",
            "visible_area": [0.0, 0.0, 10.0, 0.0],
            "freeze_frame": [
                {"teammate": True, "actor": True, "keeper": False, "location": [50.0, 40.0]},
                {"teammate": False, "actor": False, "keeper": True, "location": [118.0, 40.0]},
            ],
        }
    ]
    rows = freeze_frame_rows(1, frames)
    assert len(rows) == 2 and rows[1]["keeper"] and rows[1]["x"] == 118.0


def test_validation_passes_fixtures_and_fails_loudly() -> None:
    validate(EventIn, [event(0, "Pass", location=[1.0, 2.0]), shot(1, [100.0, 40.0])], "events")
    validate(MatchIn, [match()], "matches")
    validate(LineupIn, lineups(), "lineups")
    bad = event(0, "Pass")
    del bad["possession_team"]
    with pytest.raises(IngestValidationError, match="events 99"):
        validate(EventIn, [bad], "events 99")
    with pytest.raises(IngestValidationError):
        validate(EventIn, [event(0, "Pass", location=[1.0])], "events")  # 1-D location
