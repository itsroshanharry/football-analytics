"""Pass network on an invented chain A -> B -> C (hand-computed).

- A passes to B 3 times, from (30,40), (40,40), (50,40). B receives each at (60,30).
- B passes to C 2 times, from (60,30). C receives each at (80,50).
- An incomplete pass and a pass after the 60' substitution are excluded.

Weighted degree: A 3, B 3+2 = 5, C 2. Average position: A (40,40); B (60,30) from 3
receipts and 2 passes at the same spot; C (80,50).
Betweenness (directed, normalised by (n-1)(n-2) = 2): only the path A->C goes through
B, so B = 1/2 = 0.5, and A = C = 0.
"""

from typing import Any

import pytest

from faa.metrics.core import EventFilter
from faa.metrics.passing import first_change_minute, pass_network
from tests.fixtures import event
from tests.metrics.helpers import frame

_i = iter(range(1, 100))


def _pass(
    player: int, to: int, x: float, y: float, minute: int = 10, outcome: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {"recipient": {"id": to, "name": f"Player {to}"}}
    if outcome:
        body["outcome"] = {"name": outcome}
    return event(
        next(_i), "Pass", player_id=player, minute=minute, location=[x, y], **{"pass": body}
    )


def _receipt(player: int, x: float, y: float, minute: int = 10) -> dict[str, Any]:
    return event(next(_i), "Ball Receipt*", player_id=player, minute=minute, location=[x, y])


A, B, C = 1, 2, 3


def _events() -> list[dict[str, Any]]:
    evs = []
    for x in (30.0, 40.0, 50.0):
        evs += [_pass(A, B, x, 40.0), _receipt(B, 60.0, 30.0)]
    for _ in range(2):
        evs += [_pass(B, C, 60.0, 30.0), _receipt(C, 80.0, 50.0)]
    evs.append(_pass(A, C, 45.0, 40.0, outcome="Incomplete"))
    evs.append(
        event(
            next(_i),
            "Substitution",
            player_id=C,
            minute=60,
            substitution={"replacement": {"id": 9, "name": "Sub"}},
        )
    )
    evs.append(_pass(A, B, 50.0, 40.0, minute=70))  # after the first substitution
    return evs


def test_first_change_minute() -> None:
    assert first_change_minute(frame(_events()), "Northland") == 60


def test_pass_network_hand_computed() -> None:
    r = pass_network(frame(_events()), EventFilter(team="Northland"))
    nodes = {n["player"]: n for n in r.details["nodes"]}
    assert r.values == {"Player 1": 3, "Player 2": 5, "Player 3": 2}
    assert (nodes["Player 1"]["x"], nodes["Player 1"]["y"]) == (40.0, 40.0)
    assert (nodes["Player 2"]["x"], nodes["Player 2"]["y"]) == (60.0, 30.0)
    assert nodes["Player 2"]["betweenness"] == pytest.approx(0.5)
    assert nodes["Player 1"]["betweenness"] == 0.0
    assert r.details["edges"] == [
        {"passer": "Player 1", "recipient": "Player 2", "passes": 3},
        {"passer": "Player 2", "recipient": "Player 3", "passes": 2},
    ]
    assert r.filters["window_minutes"] == [0, 60]
    assert len(r.event_ids) == 5


def test_explicit_minute_window_overrides_default() -> None:
    r = pass_network(frame(_events()), EventFilter(team="Northland", minute_from=60, minute_to=90))
    assert r.details["total_passes"] == 1


def test_team_required() -> None:
    with pytest.raises(ValueError):
        pass_network(frame(_events()), EventFilter())
