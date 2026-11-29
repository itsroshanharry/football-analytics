"""Regression values for three real WC 2022 matches.

Checked once on 2026-11-29: goals equal the official scores; shots, xG, passes and
corner counts equal independent SQL over the events table. The other values are frozen
as a baseline, so a metric that silently changes fails here. Needs the local analyst
database and xT grid (not in CI), so the tests skip when they are absent.

Data: StatsBomb. These are derived aggregates only, no raw data.
"""

import json
from typing import Any

import pytest

from faa.config import REPO_ROOT, get_settings
from faa.metrics import basic, passing, pressing, xt
from faa.metrics import set_pieces as sp
from faa.metrics.core import EventFilter

DB = get_settings().analyst_db_path
GRID = REPO_ROOT / "artifacts" / "xt" / "grid.json"
pytestmark = pytest.mark.skipif(
    not (DB.exists() and GRID.exists()), reason="needs data/analyst.duckdb and the xT grid"
)

HOME = {3869685: "Argentina", 3857300: "Argentina", 3869220: "Morocco"}

EXPECTED: dict[int, dict[str, Any]] = {
    3869685: {
        "shots": {"Argentina": 20, "France": 10},
        "goals": {"Argentina": 3, "France": 3},
        "xg": {"Argentina": 3.106, "France": 2.2325},
        "passes": {"Argentina": 693, "France": 570},
        "pass_completion": {"Argentina": 80.8, "France": 76.1},
        "possession_share": {"Argentina": 54.9, "France": 45.1},
        "ppda": {"Argentina": 9.77, "France": 11.73},
        "pressures": {"Argentina": 167, "France": 194},
        "counterpress_regains": {"Argentina": 32.1, "France": 24.4},
        "high_turnovers": {"Argentina": 17, "France": 13},
        "pass_network_total": 317,
        "xt_added": {"Argentina": 1.3555, "France": 0.6919},
        "corners": {"inswinging": 6, "outswinging": 5},
    },
    3857300: {
        "shots": {"Argentina": 15, "Saudi Arabia": 3},
        "goals": {"Argentina": 1, "Saudi Arabia": 2},
        "xg": {"Argentina": 2.3378, "Saudi Arabia": 0.2247},
        "passes": {"Argentina": 646, "Saudi Arabia": 286},
        "pass_completion": {"Argentina": 83.9, "Saudi Arabia": 68.9},
        "possession_share": {"Argentina": 69.3, "Saudi Arabia": 30.7},
        "ppda": {"Argentina": 14.54, "Saudi Arabia": 14.75},
        "pressures": {"Argentina": 107, "Saudi Arabia": 141},
        "counterpress_regains": {"Argentina": 33.6, "Saudi Arabia": 33.3},
        "high_turnovers": {"Argentina": 12, "Saudi Arabia": 14},
        "pass_network_total": 344,
        "xt_added": {"Argentina": 1.0143, "Saudi Arabia": 0.151},
        "corners": {"other": 1, "outswinging": 8, "short": 2},
    },
    3869220: {
        "shots": {"Morocco": 6, "Spain": 12},
        "goals": {"Morocco": 0, "Spain": 0},
        "xg": {"Morocco": 0.5645, "Spain": 0.7063},
        "passes": {"Morocco": 365, "Spain": 1068},
        "pass_completion": {"Morocco": 68.5, "Spain": 89.9},
        "possession_share": {"Morocco": 25.5, "Spain": 74.5},
        "ppda": {"Morocco": 31.14, "Spain": 11.07},
        "pressures": {"Morocco": 177, "Spain": 152},
        "counterpress_regains": {"Morocco": 19.5, "Spain": 19.7},
        "high_turnovers": {"Morocco": 7, "Spain": 19},
        "pass_network_total": 159,
        "xt_added": {"Spain": 1.3838, "Morocco": 0.675},
        "corners": {"inswinging": 3, "outswinging": 1, "short": 4},
    },
}


@pytest.fixture(scope="module")
def actual() -> dict[int, dict[str, Any]]:
    from faa.db import AnalystDB
    from faa.models.xt.fit import XTGrid

    grid = XTGrid.from_dict(json.loads(GRID.read_text(encoding="utf-8")))
    out: dict[int, dict[str, Any]] = {}
    with AnalystDB(DB) as db:
        for mid, home in HOME.items():
            ev, f = db.events(mid), EventFilter(match_id=mid)
            out[mid] = {
                "shots": dict(basic.shots(ev, f).values),
                "goals": dict(basic.goals(ev, f).values),
                "xg": dict(basic.xg(ev, f).values),
                "passes": dict(basic.passes(ev, f).values),
                "pass_completion": dict(basic.pass_completion(ev, f).values),
                "possession_share": dict(basic.possession_share(ev, f).values),
                "ppda": dict(pressing.ppda(ev, f).values),
                "pressures": dict(pressing.pressures(ev, f).values),
                "counterpress_regains": dict(pressing.counterpress_regains(ev, f).values),
                "high_turnovers": dict(pressing.high_turnovers(ev, f).values),
                "pass_network_total": passing.pass_network(
                    ev, EventFilter(match_id=mid, team=home)
                ).details["total_passes"],
                "xt_added": dict(xt.xt_added(ev, f, grid).values),
                "corners": dict(sp.set_pieces(ev, f, kind="corner").values),
            }
    return out


@pytest.mark.parametrize("match_id", list(HOME))
@pytest.mark.parametrize("metric", list(EXPECTED[3869685]))
def test_regression(actual: dict[int, dict[str, Any]], match_id: int, metric: str) -> None:
    got, want = actual[match_id][metric], EXPECTED[match_id][metric]
    if isinstance(want, dict):
        assert got == pytest.approx(want, abs=1e-4)
    else:
        assert got == want


def test_goals_match_official_scores() -> None:
    from faa.db import AnalystDB

    with AnalystDB(DB) as db:
        for mid in HOME:
            m = db.match(mid)
            goals = basic.goals(db.events(mid), EventFilter(match_id=mid)).values
            assert (goals[m["home_team"]], goals[m["away_team"]]) == (
                m["home_score"],
                m["away_score"],
            )
