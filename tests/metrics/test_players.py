"""Player rankings: a team metric's counted events, credited to each event's player.

Invented match (Northland vs Southland):
- Player 9 (N): a goal (our xG 0.4, StatsBomb 0.5) and a shot off target (0.2, 0.1)
- Player 10 (N): a saved shot (0.1, 0.1)
- Player 20 (S): a shot off target (0.05, 0.05)
- an own goal credited to Northland ("Own Goal For", no player): a team goal, no one's
- a shootout goal by Player 9 (period 5): never counts

Shots: Player 9 2, Player 10 1, Player 20 1. Goals: Player 9 1 (Northland's team total
is 2 with the own goal). Our xG: Player 9 0.6, Player 10 0.1, Player 20 0.05.
"""

import pytest

from faa.metrics import basic
from faa.metrics.aggregate import tournament_table
from faa.metrics.core import EventFilter
from faa.metrics.players import BY_PLAYER, by_player
from tests.fixtures import AWAY, event, shot
from tests.metrics.helpers import frame

N = "Northland"


def _match(match_id: int = 1):  # type: ignore[no-untyped-def]
    events = [
        {**shot(1, [110.0, 40.0], outcome="Goal", xg=0.5), "player": {"id": 9, "name": "Player 9"}},
        {**shot(2, [100.0, 30.0], xg=0.1), "player": {"id": 9, "name": "Player 9"}},
        shot(3, [105.0, 45.0], outcome="Saved", xg=0.1),
        {**shot(4, [98.0, 40.0], xg=0.05), "team": AWAY, "possession_team": AWAY,
         "player": {"id": 20, "name": "Player 20"}},
        event(5, "Own Goal For", player_id=None),
        {**shot(6, [108.0, 40.0], outcome="Goal", xg=0.76, period=5),
         "player": {"id": 9, "name": "Player 9"}},
    ]  # fmt: skip
    xg = {"ev-0001": 0.4, "ev-0002": 0.2, "ev-0003": 0.1, "ev-0004": 0.05, "ev-0006": 0.7}
    return frame(events, xg, match_id=match_id)


def test_shots_and_goals_are_credited_to_the_player() -> None:
    df = _match()
    shots = by_player(basic.shots(df, EventFilter()), df)
    assert shots.values == {"Player 9": 2, "Player 10": 1, "Player 20": 1}
    assert shots.details["players"] == [
        {"player": "Player 9", "team": N}, {"player": "Player 10", "team": N},
        {"player": "Player 20", "team": "Southland"},
    ]  # fmt: skip
    assert shots.filters["by"] == "player"
    goals = by_player(basic.goals(df, EventFilter()), df)
    assert goals.values == {"Player 9": 1}  # the own goal is Northland's, not a player's
    assert goals.event_ids == ["ev-0001"]


def test_xg_sums_the_chosen_model() -> None:
    df = _match()
    assert by_player(basic.xg(df, EventFilter()), df).values == {
        "Player 9": 0.6, "Player 10": 0.1, "Player 20": 0.05
    }  # fmt: skip
    statsbomb = by_player(basic.xg(df, EventFilter(), source="statsbomb"), df)
    assert statsbomb.values["Player 9"] == 0.6 and statsbomb.filters["source"] == "statsbomb"


def test_team_filter_keeps_one_teams_players() -> None:
    df = _match()
    assert set(by_player(basic.shots(df, EventFilter(team=N)), df).values) == {
        "Player 9", "Player 10"
    }  # fmt: skip


def test_metrics_that_are_not_counts_are_refused() -> None:
    assert "ppda" not in BY_PLAYER and "offsides" not in BY_PLAYER
    df = _match()
    with pytest.raises(ValueError, match="by player"):
        by_player(basic.pass_completion(df, EventFilter()), df)


def test_tournament_per_match_counts_every_match_played() -> None:
    """Player 9 shoots in match 1 only but played both: 2 shots over 2 matches."""
    m1 = _match(1)
    a_pass = event(1, "Pass", location=[50.0, 40.0], **{"pass": {"end_location": [60.0, 40.0]}})
    m2 = frame([a_pass], match_id=2)
    rs = [by_player(basic.shots(m, EventFilter()), m) for m in (m1, m2)]
    rows = {r["key"]: r for r in tournament_table("shots", rs, appearances={"Player 9": 2})}
    assert rows["Player 9"] == {"key": "Player 9", "matches": 2, "value": 2, "per_match": 1.0,
                                "rank": 1}  # fmt: skip
    assert rows["Player 10"]["matches"] == 1  # no appearance count given: matches with a shot
