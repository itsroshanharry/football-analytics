"""query_events compiles to parameterised SQL; values never enter the SQL text."""

import pytest
from pydantic import ValidationError

from faa.tools.query import QuerySpec, compile_query


def test_compile_binds_every_value() -> None:
    spec = QuerySpec(
        match_id=7,
        event_types=["Shot", "Pass"],
        team="Northland",
        period=2,
        minute_from=60,
        minute_to=75,
        zone="box",
        outcome="Goal",
    )
    sql, count_sql, params = compile_query(spec)
    assert params == [7, "Shot", "Pass", "Northland", 2, "Goal", 60, 75]
    assert "Northland" not in sql and "Goal" not in sql
    assert "e.location_x >= 102" in sql  # zone comes from the whitelist
    assert sql.endswith("LIMIT ? OFFSET ?") and count_sql.startswith("SELECT count(*)")


def test_injection_attempts_stay_parameters() -> None:
    evil = "x'; DROP TABLE events; --"
    sql, _, params = compile_query(QuerySpec(team=evil, player=evil))
    assert "DROP" not in sql
    assert params == [evil, evil]


def test_validation_rejects_bad_specs() -> None:
    with pytest.raises(ValidationError):
        QuerySpec(event_types=["Goal"])  # not an event type
    with pytest.raises(ValidationError):
        QuerySpec(limit=1000)  # above the cap
    with pytest.raises(ValidationError):
        QuerySpec(columns=["details"])  # type: ignore[list-item]  # not whitelisted
    with pytest.raises(ValidationError):
        QuerySpec(sql="SELECT 1")  # type: ignore[call-arg]  # no free-form SQL field


def test_id_column_always_returned_and_completed_filter() -> None:
    sql, _, _ = compile_query(QuerySpec(columns=["minute"], completed=True))
    assert sql.startswith("SELECT e.id AS id, e.minute AS minute")
    assert "e.outcome IS NULL" in sql
