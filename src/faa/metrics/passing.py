"""Pass networks: who passes to whom, and where players are on average.

By default the window runs from kick-off until the team's first substitution (or red
card), so all players are on the pitch together. That is the usual convention, and it
keeps average positions meaningful. A minute filter overrides it.
"""

from __future__ import annotations

from typing import Any

import networkx as nx
import polars as pl

from faa.metrics.core import EventFilter, MetricResult, apply_filter, enrich, ids

RED_CARDS = ("Red Card", "Second Yellow")


def first_change_minute(events: pl.DataFrame, team: str) -> int | None:
    """Minute of the team's first substitution or sending-off, if any."""
    ev = enrich(events).filter((pl.col("team") == team) & (pl.col("period") < 5))
    card = pl.col("details").str.json_path_match("$.bad_behaviour.card.name").is_in(RED_CARDS) | (
        pl.col("details").str.json_path_match("$.foul_committed.card.name").is_in(RED_CARDS)
    )
    changes = ev.filter((pl.col("type") == "Substitution") | card.fill_null(False))
    return int(changes["minute"].min()) if changes.height else None  # type: ignore[arg-type]


def pass_network(events: pl.DataFrame, f: EventFilter) -> MetricResult:
    """Completed passes between teammates and each player's average position.

    Nodes: mean location of a player's passes and ball receipts, plus passes made and
    received, weighted degree (passes in + out) and betweenness centrality (shortest
    paths use 1 / pass count as distance, so frequent links are "short").
    `values` = weighted degree per player.
    """
    if f.team is None:
        raise ValueError("pass_network needs a team")
    window = f
    if f.minute_from is None and f.minute_to is None:
        change = first_change_minute(
            events.filter(pl.col("match_id") == f.match_id) if f.match_id else events, f.team
        )
        window = EventFilter(f.match_id, f.team, f.player, f.period, 0, change, f.zone)
    ev = apply_filter(enrich(events), window)
    passes = ev.filter(
        (pl.col("type") == "Pass")
        & pl.col("outcome").is_null()
        & pl.col("pass_recipient").is_not_null()
    )
    receipts = ev.filter((pl.col("type") == "Ball Receipt*") & pl.col("outcome").is_null())
    touches = pl.concat(
        [
            passes.select("player", "location_x", "location_y"),
            receipts.select("player", "location_x", "location_y"),
        ]
    ).drop_nulls()

    edges = (
        passes.group_by(
            pl.col("player").alias("passer"), pl.col("pass_recipient").alias("recipient")
        )
        .len("passes")
        .sort("passes", descending=True)
    )
    graph = nx.DiGraph()
    for passer, recipient, n in edges.iter_rows():
        graph.add_edge(passer, recipient, passes=n, distance=1.0 / n)
    betweenness: dict[str, float] = (
        nx.betweenness_centrality(graph, weight="distance", normalized=True)
        if graph.number_of_nodes() > 2
        else {}
    )
    made = dict(passes.group_by("player").len().iter_rows())
    received = dict(passes.group_by("pass_recipient").len().iter_rows())
    positions = touches.group_by("player").agg(
        pl.col("location_x").mean(), pl.col("location_y").mean()
    )
    nodes: list[dict[str, Any]] = [
        {
            "player": p,
            "x": round(float(x), 2),
            "y": round(float(y), 2),
            "passes_made": int(made.get(p, 0)),
            "passes_received": int(received.get(p, 0)),
            "weighted_degree": int(made.get(p, 0)) + int(received.get(p, 0)),
            "betweenness": round(float(betweenness.get(p, 0.0)), 4),
        }
        for p, x, y in positions.sort("player").iter_rows()
    ]
    return MetricResult(
        "pass_network",
        {n["player"]: n["weighted_degree"] for n in nodes},
        "completed passes in + out",
        {**f.as_dict(), "window_minutes": [window.minute_from, window.minute_to]},
        ids(passes),
        {
            "nodes": nodes,
            "edges": [
                dict(zip(("passer", "recipient", "passes"), e, strict=True))
                for e in edges.iter_rows()
            ],
            "total_passes": passes.height,
        },
    )
