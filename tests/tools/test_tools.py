"""Integration tests: every tool against an invented database, plus the MCP server.

Fixture: matches 1001 and 1002, Northland vs Southland, each with both Starting XIs, a
Half Start, one Northland shot ("<match>-ev-0001"; our xG 0.3 in match 1001 only) and
158 Northland passes.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from faa.tools.context import MAX_EVENT_IDS, MAX_GET_EVENTS, ToolContext, ToolError
from faa.tools.registry import METRICS, call_tool
from tests.tools.conftest import N_EVENTS

N_PASSES = N_EVENTS - 2


def _call(ctx: ToolContext, tool: str, **args: Any) -> dict[str, Any]:
    out = call_tool(ctx, tool, args).data
    assert set(out) == {"result", "provenance"}
    assert out["provenance"]["tool"] == tool
    assert "StatsBomb" in out["provenance"]["source"]
    json.dumps(out)  # always JSON-serialisable
    return out


def test_list_matches_and_filters(ctx: ToolContext) -> None:
    r = _call(ctx, "list_matches")["result"]
    assert [m["match_id"] for m in r["matches"]] == [1001, 1002]
    assert _call(ctx, "list_matches", team="northland")["result"]["count"] == 2
    with pytest.raises(ToolError, match="Valid teams"):
        _call(ctx, "list_matches", team="Atlantis")


def test_match_summary(ctx: ToolContext) -> None:
    out = _call(ctx, "get_match_summary", match_id=1001)
    r = out["result"]
    assert r["score"] == {"Northland": 1, "Southland": 0}
    assert r["stats"]["Northland"]["shots"] == 1
    assert r["stats"]["Northland"]["xg"] == 0.3
    assert r["stats"]["Southland"]["shots"] == 0
    assert r["goals"] == [] and r["scorers"] == {}  # the fixture shot is not a goal
    assert r["lineups"]["Northland"]["starting_xi"][0]["player"] == "Player 10"
    assert "1001-ev-0001" in out["provenance"]["event_ids"]


def test_list_metrics(ctx: ToolContext) -> None:
    r = _call(ctx, "list_metrics")["result"]
    assert {m["name"] for m in r["metrics"]} == set(METRICS)
    assert all(m["available"] for m in r["metrics"])


def test_compute_metric_with_handle_paging(ctx: ToolContext) -> None:
    out = _call(ctx, "compute_metric", name="passes", match_id=1001)
    assert out["result"]["values"] == {"Northland": N_PASSES, "Southland": 0}
    prov = out["provenance"]
    assert prov["n_event_ids"] == N_PASSES and len(prov["event_ids"]) == MAX_EVENT_IDS
    # The 58 IDs past the inline 100 come back in pages of at most 50.
    handle = prov["event_ids_handle"]
    page = _call(ctx, "get_events", handle=handle, offset=MAX_EVENT_IDS)["result"]
    assert (page["returned"], page["next_offset"]) == (
        MAX_GET_EVENTS,
        MAX_EVENT_IDS + MAX_GET_EVENTS,
    )
    last = _call(ctx, "get_events", handle=handle, offset=page["next_offset"])["result"]
    assert last["returned"] == N_PASSES - MAX_EVENT_IDS - MAX_GET_EVENTS
    assert "next_offset" not in last
    assert all(e["type"] == "Pass" for e in page["events"] + last["events"])


def test_compute_metric_filters_and_names(ctx: ToolContext) -> None:
    out = _call(
        ctx, "compute_metric", name="shots", match_id=1001, team="NORTHLAND", player="Player 10"
    )
    assert out["result"]["values"] == {"Northland": 1}
    assert out["provenance"]["params"]["team"] == "NORTHLAND"
    assert out["provenance"]["filters"]["team"] == "Northland"  # resolved name


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"name": "shots", "match_id": 1001, "kind": "corner"}, "do not apply"),
        ({"name": "pass_network", "match_id": 1001}, "needs a team"),
        ({"name": "shots", "match_id": 9}, "Unknown match_id"),
        ({"name": "shots", "match_id": 1001, "player": "Nobody"}, "not in match"),
        ({"name": "nonsense", "match_id": 1001}, "Invalid arguments"),
        ({"name": "shots", "match_id": 1001, "minute_from": -5}, "Invalid arguments"),
    ],
)
def test_compute_metric_errors_are_actionable(
    ctx: ToolContext, args: dict[str, Any], message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        call_tool(ctx, "compute_metric", args)


def test_query_events_paging_and_columns(ctx: ToolContext) -> None:
    r = _call(
        ctx,
        "query_events",
        match_id=1001,
        event_types=["Pass"],
        limit=5,
        columns=["minute", "team"],
    )["result"]
    assert (r["returned"], r["total_matching"], r["next_offset"]) == (5, N_PASSES, 5)
    assert set(r["rows"][0]) == {"id", "minute", "team"}
    shots = _call(ctx, "query_events", event_types=["Shot"], columns=["xg"])["result"]
    assert [row["xg"] for row in shots["rows"]] == [0.3, None]  # 1002's shot has no xG row


def test_query_events_rejects_sql_and_unknown_team(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="Extra inputs"):
        call_tool(ctx, "query_events", {"sql": "DROP TABLE events"})
    with pytest.raises(ToolError, match="not in"):
        call_tool(ctx, "query_events", {"team": "x'; DROP TABLE events; --"})
    assert (
        _call(ctx, "query_events", event_types=["Pass"])["result"]["total_matching"] == 2 * N_PASSES
    )


def test_make_chart_writes_image_and_returns_data(ctx: ToolContext) -> None:
    out = call_tool(ctx, "make_chart", {"chart": "shot_map", "match_id": 1001})
    r = out.data["result"]
    assert out.png is not None and out.png.startswith(b"\x89PNG")
    assert r["data"]["xg_totals"] == {"Northland": 0.3, "Southland": 0.0}
    assert ctx.charts_dir.joinpath(r["image_ref"].split("\\")[-1].split("/")[-1]).exists()
    with pytest.raises(ToolError, match="needs a team"):
        call_tool(ctx, "make_chart", {"chart": "pressure_heatmap", "match_id": 1001})


def test_get_events_by_id(ctx: ToolContext) -> None:
    r = _call(ctx, "get_events", event_ids=["1001-ev-0001", "missing-id"])["result"]
    assert r["returned"] == 1
    assert r["missing"] == ["missing-id"]
    assert r["events"][0]["details"]["shot"]["statsbomb_xg"] == 0.1
    with pytest.raises(ToolError, match="exactly one"):
        call_tool(ctx, "get_events", {})


def test_list_matches_empty_result_explains(ctx: ToolContext) -> None:
    r = _call(ctx, "list_matches", team="Northland", stage="Final")["result"]
    assert r["count"] == 0 and "retry with only the team" in r["note"]


def test_compute_metric_names_the_leader(ctx: ToolContext) -> None:
    r = _call(ctx, "compute_metric", name="shots", match_id=1001)["result"]
    assert r["leader"] == {"highest": "Northland", "lowest": "Southland"}


def test_compare_metric_differences_are_computed_in_code(ctx: ToolContext) -> None:
    out = _call(
        ctx,
        "compare_metric",
        name="passes",
        a={"match_id": 1001, "minute_from": 0, "minute_to": 1, "label": "first minute"},
        b={"match_id": 1001, "minute_from": 1, "minute_to": 90},
    )
    r = out["result"]
    assert r["a"]["label"] == "first minute" and r["b"]["label"] == "b"
    assert r["a"]["values"] == {"Northland": N_PASSES, "Southland": 0}
    north = next(d for d in r["differences"] if d["key"] == "Northland")
    assert north == {
        "key": "Northland",
        "a": N_PASSES,
        "b": 0,
        "b_minus_a": -N_PASSES,
        "pct_change": -100.0,
    }
    assert out["provenance"]["n_event_ids"] == N_PASSES
    # Fixture events are all at minute 0: window a covers 1 minute, b none.
    assert r["a"]["window_minutes"] == 1 and r["a"]["per_90"]["Northland"] == 90 * N_PASSES


def test_compare_metric_two_teams(ctx: ToolContext) -> None:
    r = _call(
        ctx,
        "compare_metric",
        name="shots",
        a={"match_id": 1001, "team": "Northland"},
        b={"match_id": 1001, "team": "Southland"},
    )["result"]
    assert r["differences"] == [
        {"a_key": "Northland", "b_key": "Southland", "a": 1, "b": 0, "b_minus_a": -1,
         "pct_change": -100.0}
    ]  # fmt: skip


def test_compare_metric_rejects_non_scalar_metrics(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="single-number"):
        call_tool(
            ctx,
            "compare_metric",
            {"name": "pass_network", "a": {"match_id": 1001}, "b": {"match_id": 1002}},
        )


def test_tournament_metric_sums_and_ranks(ctx: ToolContext) -> None:
    out = _call(ctx, "tournament_metric", name="shots")
    r = out["result"]
    assert r["matches_counted"] == 2
    assert r["ranking"] == [
        {"key": "Northland", "matches": 2, "value": 2, "per_match": 1.0, "rank": 1},
        {"key": "Southland", "matches": 2, "value": 0, "per_match": 0.0, "rank": 2},
    ]
    assert out["provenance"]["match_ids"] == [1001, 1002]


def test_tournament_metric_filters(ctx: ToolContext) -> None:
    r = _call(ctx, "tournament_metric", name="xg", team="southland")["result"]
    assert [row["key"] for row in r["ranking"]] == ["Southland"]
    r = _call(ctx, "tournament_metric", name="pass_completion")["result"]
    assert r["unit"] == "%" and "pooled" in r["aggregation"]
    r = _call(ctx, "tournament_metric", name="shots", player="Player 10")["result"]
    assert r["ranking"][0]["key"] == "Player 10" and r["ranking"][0]["value"] == 2
    with pytest.raises(ToolError, match="No match"):
        call_tool(ctx, "tournament_metric", {"name": "shots", "stage": "Final"})


def test_player_rankings(ctx: ToolContext) -> None:
    out = _call(ctx, "tournament_metric", name="shots", by="player")
    r = out["result"]
    assert r["ranking"] == [{"key": "Player 10", "team": "Northland", "matches": 2, "value": 2,
                             "per_match": 1.0, "rank": 1}]  # fmt: skip
    assert r["ranked_by"] == "player"
    assert out["provenance"]["n_event_ids"] == 2  # the two shots, not every pass
    one = _call(ctx, "compute_metric", name="shots", match_id=1001, by="player")["result"]
    assert one["values"] == {"Player 10": 1}
    assert one["details"]["players"] == [{"player": "Player 10", "team": "Northland"}]
    with pytest.raises(ToolError, match="by='player'"):
        call_tool(ctx, "tournament_metric", {"name": "ppda", "by": "player"})
