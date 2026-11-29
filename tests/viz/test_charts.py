"""Every chart returns a PNG plus data that matches the metric it is built from."""

from typing import Any

import pytest

from faa.metrics import basic
from faa.metrics.core import EventFilter
from faa.viz import charts
from tests.metrics.helpers import frame
from tests.metrics.test_basic import XG, _match
from tests.metrics.test_passing import _events as network_events
from tests.metrics.test_set_pieces import XG as SP_XG
from tests.metrics.test_set_pieces import _events as set_piece_events
from tests.models.test_xt_fit import _fit

PNG = b"\x89PNG\r\n\x1a\n"


def _ok(result: Any) -> None:
    assert result.png.startswith(PNG) and len(result.png) > 10_000
    assert result.title
    assert result.as_dict()["chart"] == result.chart


def test_shot_map_data_matches_metric() -> None:
    df = frame(_match(), XG)
    r = charts.shot_map(df, EventFilter())
    _ok(r)
    assert r.data["xg_totals"] == basic.xg(df, EventFilter()).values
    assert {s["event_id"] for s in r.data["shots"]} == set(basic.shots(df, EventFilter()).event_ids)
    away = next(s for s in r.data["shots"] if s["team"] == "Southland")
    assert (away["plot_x"], away["plot_y"]) == (120 - away["x"], 80 - away["y"])  # mirrored


def test_xg_timeline_chart() -> None:
    df = frame(_match(), XG)
    r = charts.xg_timeline(df, EventFilter())
    _ok(r)
    assert r.data["totals"] == basic.xg_timeline(df, EventFilter()).values


def test_pass_network_chart_links_respect_threshold() -> None:
    r = charts.pass_network_chart(
        frame(network_events()), EventFilter(team="Northland"), min_passes=3
    )
    _ok(r)
    assert r.data["links"] == [{"players": ["Player 1", "Player 2"], "passes": 3}]


def test_pressure_heatmap_counts_sum_to_total() -> None:
    from tests.metrics.test_pressing import _events as pressing_events

    r = charts.pressure_heatmap(frame(pressing_events()), EventFilter(team="Northland"))
    _ok(r)
    assert sum(sum(row) for row in r.data["counts"]) == r.data["total"] == 1
    with pytest.raises(ValueError):
        charts.pressure_heatmap(frame(pressing_events()), EventFilter())


def test_xt_pass_map() -> None:
    from tests.metrics.test_xt import _events as xt_events

    r = charts.xt_pass_map(frame(xt_events()), EventFilter(), _fit(), top_n=2)
    _ok(r)
    assert [m["event_id"] for m in r.data["moves"]] == r.event_ids
    assert len(r.data["moves"]) == 2


def test_set_piece_map() -> None:
    r = charts.set_piece_map(frame(set_piece_events(), SP_XG), EventFilter(), kind="corner")
    _ok(r)
    assert set(r.data["colours"]) == {"inswinging", "outswinging", "short"}


def test_clock_minute() -> None:
    assert charts.clock_minute(22) == 23
