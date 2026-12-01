"""Generate the eval bank: questions plus ground truth computed by code (PLAN.md §7.1).

The answers come straight from the data (SQL for simple lookups) or from the tested
metric code (`faa.metrics`, via the tool registry), never from an LLM. Templates are
sampled over matches, teams and players with a fixed seed, so a bank is reproducible.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from typing import Any

from faa.evals.bank import Call, Chart, Number, Question
from faa.evals.handwritten import handwritten
from faa.tools.context import ToolContext
from faa.tools.registry import call_tool

# Display tolerances: answers round xG/xT and PPDA to 2 dp, percentages to 1 dp.
TOL = {"count": 0.4, "xg": 0.011, "xt": 0.011, "ppda": 0.011, "pct": 0.06}

Match = dict[str, Any]


def _metric(ctx: ToolContext, **args: Any) -> dict[str, Any]:
    out: dict[str, Any] = call_tool(ctx, "compute_metric", args).data["result"]
    return out


def _sides(m: Match) -> Iterator[tuple[str, str]]:
    yield m["home_team"], m["away_team"]
    yield m["away_team"], m["home_team"]


def _pairs(rng: random.Random, matches: list[Match], n: int) -> list[tuple[Match, str, str]]:
    """n (match, team, opponent) samples, without repeats."""
    return _sample(rng, [(m, t, o) for m in matches for t, o in _sides(m)], n)


def _sample(rng: random.Random, pool: list[Any], n: int) -> list[Any]:
    """Up to n items without repeats (fewer if the pool is small, as in test fixtures)."""
    return rng.sample(pool, min(n, len(pool)))


def pos(name: str) -> str:
    """Possessive: "Spain's", "United States'"."""
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def slug(*parts: object) -> str:
    return "-".join(str(p).lower().replace(" ", "_").replace("'", "") for p in parts)


def _q(qid: str, category: str, template: str, question: str, **expected: Any) -> Question:
    return Question.model_validate(
        {
            "id": qid,
            "category": category,
            "template": template,
            "question": question,
            "expected": expected,
        }
    )


# --- lookup --------------------------------------------------------------------------


def lookup_score(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    for m in _sample(rng, matches, 20):
        h, a = m["home_team"], m["away_team"]
        out.append(
            _q(
                f"lookup-score-{m['match_id']}",
                "lookup",
                "lookup.score",
                f"What was the score in {h} vs {a}?",
                status="answered",
                numbers=[
                    Number(value=m["home_score"], label=h),
                    Number(value=m["away_score"], label=a),
                ],
                calls=[Call(tools=["list_matches", "get_match_summary"])],
            )
        )
    return out


def _scorers(ctx: ToolContext, match_id: int) -> dict[str, dict[str, int]]:
    """team -> {scorer display name: goals}, normal and extra time only."""
    rows = ctx.db.con.execute(
        "SELECT e.team, coalesce(l.nickname, e.player), count(*) FROM events e "
        "LEFT JOIN lineups l ON l.match_id = e.match_id AND l.player_id = e.player_id "
        "WHERE e.match_id = ? AND e.type = 'Shot' AND e.outcome = 'Goal' AND e.period < 5 "
        "GROUP BY 1, 2 ORDER BY 1, 2",
        [match_id],
    ).fetchall()
    out: dict[str, dict[str, int]] = {}
    for team, name, n in rows:
        out.setdefault(str(team), {})[str(name)] = int(n)
    return out


def _has_own_goal(ctx: ToolContext, match_id: int) -> bool:
    sql = "SELECT count(*) FROM events WHERE match_id = ? AND type = 'Own Goal For'"
    return bool(ctx.db.con.execute(sql, [match_id]).fetchall()[0][0])


def lookup_scorers(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    pool = [
        (m, t, o)
        for m in matches
        if not _has_own_goal(ctx, m["match_id"])
        for t, o in _sides(m)
        if _scorers(ctx, m["match_id"]).get(t)
    ]
    for m, team, opp in _sample(rng, pool, 20):
        scorers = _scorers(ctx, m["match_id"])[team]
        out.append(
            _q(
                slug("lookup-scorers", m["match_id"], team),
                "lookup",
                "lookup.scorers",
                f"Who scored for {team} against {opp}?",
                status="answered",
                entities_all=sorted(scorers),
                calls=[
                    Call(
                        tools=["get_match_summary", "query_events"],
                        args={"match_id": m["match_id"]},
                    )
                ],
            )
        )
    return out


def lookup_shots(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    for m, team, opp in _pairs(rng, matches, 20):
        v = _metric(ctx, name="shots", match_id=m["match_id"], team=team)["values"][team]
        out.append(
            _q(
                slug("lookup-shots", m["match_id"], team),
                "lookup",
                "lookup.shots",
                f"How many shots did {team} have against {opp}?",
                status="answered",
                numbers=[Number(value=v, label=f"{team} shots")],
                calls=[Call(tools=["compute_metric", "get_match_summary"])],
            )
        )
    return out


# --- metric --------------------------------------------------------------------------


def _metric_template(
    name: str,
    template: str,
    phrase: Callable[[str, str], str],
    tol: float,
    n: int,
    extra: dict[str, Any] | None = None,
    pick: Callable[[dict[str, Any], str], float | None] | None = None,
) -> Callable[[ToolContext, random.Random, list[Match]], list[Question]]:
    def gen(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
        out: list[Question] = []
        for m, team, opp in _pairs(rng, matches, n):
            args = {"name": name, "match_id": m["match_id"], "team": team, **(extra or {})}
            r = _metric(ctx, **args)
            v = pick(r, team) if pick else r["values"].get(team)
            if v is None:
                continue
            out.append(
                _q(
                    slug(template.replace(".", "-"), m["match_id"], team),
                    "metric",
                    template,
                    phrase(team, opp),
                    status="answered",
                    numbers=[Number(value=v, tol=tol, label=f"{team} {name}")],
                    calls=[
                        Call(
                            tools=["compute_metric", "compare_metric"],
                            args={"name": name, **(extra or {})},
                        )
                    ],
                )
            )
        return out

    return gen


def _completed(r: dict[str, Any], team: str) -> float | None:
    v = r["details"]["completed"].get(team)
    return None if v is None else float(v)


metric_xg = _metric_template(
    "xg", "metric.xg", lambda t, o: f"What was {pos(t)} xG against {o}?", TOL["xg"], 20
)
metric_ppda = _metric_template(
    "ppda", "metric.ppda", lambda t, o: f"What was {pos(t)} PPDA against {o}?", TOL["ppda"], 15
)
metric_pass_pct = _metric_template(
    "pass_completion",
    "metric.pass_completion",
    lambda t, o: f"What was {pos(t)} pass completion rate against {o}?",
    TOL["pct"],
    15,
)
metric_possession = _metric_template(
    "possession_share",
    "metric.possession",
    lambda t, o: f"How much possession did {t} have against {o}?",
    TOL["pct"],
    10,
)
metric_shots_2h = _metric_template(
    "shots",
    "metric.shots_second_half",
    lambda t, o: f"How many shots did {t} take in the second half against {o}?",
    TOL["count"],
    15,
    {"period": 2},
)


def metric_passes_window(
    ctx: ToolContext, rng: random.Random, matches: list[Match]
) -> list[Question]:
    out: list[Question] = []
    for i, (m, team, opp) in enumerate(_pairs(rng, matches, 15)):
        minutes = (15, 30, 45)[i % 3]
        r = _metric(ctx, name="passes", match_id=m["match_id"], team=team, minute_to=minutes)
        v = r["details"]["completed"][team]
        out.append(
            _q(
                slug(f"metric-passes-first{minutes}", m["match_id"], team),
                "metric",
                "metric.passes_window",
                f"How many passes did {team} complete in the first {minutes} minutes "
                f"against {opp}?",
                status="answered",
                numbers=[Number(value=v, label=f"{team} completed passes")],
                calls=[
                    Call(tools=["compute_metric"], args={"name": "passes", "minute_to": minutes})
                ],
            )
        )
    return out


# --- comparative ---------------------------------------------------------------------


def _compare_template(
    name: str, template: str, phrase: Callable[[str, str], str], lowest_wins: bool, n: int
) -> Callable[[ToolContext, random.Random, list[Match]], list[Question]]:
    def gen(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
        out: list[Question] = []
        for m in rng.sample(matches, len(matches)):
            if len(out) >= n:
                break
            h, a = m["home_team"], m["away_team"]
            vals = _metric(ctx, name=name, match_id=m["match_id"])["values"]
            if vals.get(h) is None or vals.get(a) is None or vals[h] == vals[a]:
                continue
            pick = min if lowest_wins else max
            winner = pick((h, a), key=lambda t: vals[t])
            out.append(
                _q(
                    f"{template.replace('.', '-')}-{m['match_id']}",
                    "comparative",
                    template,
                    phrase(h, a),
                    status="answered",
                    entity=winner,
                    candidates=[h, a],
                    calls=[Call(tools=["compute_metric", "compare_metric"], args={"name": name})],
                )
            )
        return out

    return gen


compare_ppda = _compare_template(
    "ppda",
    "comparative.ppda",
    lambda h, a: f"Who pressed more intensely in {h} vs {a}, by PPDA?",
    True,
    20,
)
compare_xg = _compare_template(
    "xg", "comparative.xg", lambda h, a: f"Which team had more xG in {h} vs {a}?", False, 15
)
compare_on_target = _compare_template(
    "shots_on_target",
    "comparative.shots_on_target",
    lambda h, a: f"Which team had more shots on target in {h} vs {a}?",
    False,
    15,
)


# --- multi-step ----------------------------------------------------------------------


def multi_xt_player(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    for m, team, opp in _pairs(rng, matches, 30):
        if len(out) >= 15:
            break
        args = {"name": "xt_added", "match_id": m["match_id"], "team": team, "by": "player",
                "move_type": "pass", "progressive_only": True}  # fmt: skip
        vals = {k: v for k, v in _metric(ctx, **args)["values"].items() if v is not None}
        ranked = sorted(vals.items(), key=lambda kv: -kv[1])
        if len(ranked) < 2 or round(ranked[0][1], 2) == round(ranked[1][1], 2):
            continue  # no clear leader at display precision
        top, v = ranked[0]
        out.append(
            _q(
                slug("multi-xt-player", m["match_id"], team),
                "multi_step",
                "multi.xt_top_player",
                f"Which {team} player added the most xT with progressive passes against {opp}?",
                status="answered",
                entity=top,
                candidates=sorted(vals),
                numbers=[Number(value=v, tol=TOL["xt"], label=f"{top} xT")],
                calls=[
                    Call(
                        tools=["compute_metric"],
                        args={"name": "xt_added", "by": "player", "progressive_only": True},
                    )
                ],
            )
        )
    return out


def _tournament(ctx: ToolContext, **args: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = call_tool(ctx, "tournament_metric", args).data["result"]["ranking"]
    return rows


def multi_tournament(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    specs = [
        ("ppda", None, "Which team pressed most intensely across the whole World Cup, by PPDA?", TOL["ppda"]),  # noqa: E501
        ("ppda", "Group Stage", "Which team pressed most intensely in the group stage, by PPDA?", TOL["ppda"]),  # noqa: E501
        ("xg", None, "Which team created the most xG across the whole tournament?", TOL["xg"]),
        ("shots", None, "Which team took the most shots across the World Cup?", TOL["count"]),
        ("pass_completion", None, "Which team had the best pass completion rate across the tournament?", TOL["pct"]),  # noqa: E501
        ("high_turnovers", None, "Which team won the ball back high up the pitch most often across the World Cup?", TOL["count"]),  # noqa: E501
    ]  # fmt: skip
    out: list[Question] = []
    for name, stage, text, tol in specs:
        rows = _tournament(ctx, name=name, **({"stage": stage} if stage else {}), limit=3)
        if len(rows) < 2 or rows[0]["value"] == rows[1]["value"]:
            continue
        out.append(
            _q(
                slug("multi-tournament", name, stage or "all"),
                "multi_step",
                "multi.tournament_leader",
                text,
                status="answered",
                entity=rows[0]["key"],
                numbers=[Number(value=rows[0]["value"], tol=tol, label=rows[0]["key"])],
                calls=[Call(tools=["tournament_metric"], args={"name": name})],
            )
        )
    # Tournament xT for the top players by total.
    for row in _tournament(ctx, name="xt_added", by="player", limit=10):
        player = row["key"]
        out.append(
            _q(
                slug("multi-tournament-xt", player),
                "multi_step",
                "multi.tournament_player_xt",
                f"How much xT did {player} add across the whole tournament?",
                status="answered",
                numbers=[Number(value=row["value"], tol=TOL["xt"], label=f"{player} xT")],
                calls=[Call(tools=["tournament_metric"], args={"name": "xt_added"})],
            )
        )
    return out


def multi_ppda_change(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    for m, team, opp in _pairs(rng, matches, 20):
        if len(out) >= 10:
            break
        r = call_tool(
            ctx,
            "compare_metric",
            {
                "name": "ppda",
                "a": {"match_id": m["match_id"], "team": team, "minute_to": 60},
                "b": {"match_id": m["match_id"], "team": team, "minute_from": 60},
            },
        ).data["result"]
        before, after = r["a"]["values"].get(team), r["b"]["values"].get(team)
        if before is None or after is None:
            continue
        out.append(
            _q(
                slug("multi-ppda-change", m["match_id"], team),
                "multi_step",
                "multi.ppda_change_60",
                f"How did {pos(team)} PPDA change after the 60th minute against {opp}?",
                status="answered",
                numbers=[
                    Number(value=before, tol=TOL["ppda"], label="PPDA before 60'"),
                    Number(value=after, tol=TOL["ppda"], label="PPDA after 60'"),
                ],
                calls=[Call(tools=["compare_metric", "compute_metric"], args={"name": "ppda"})],
            )
        )
    return out


# --- chart ---------------------------------------------------------------------------


def charts(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    for m, team, opp in _pairs(rng, matches, 10):
        out.append(
            _q(
                slug("chart-pass-network", m["match_id"], team),
                "chart",
                "chart.pass_network",
                f"Show me {pos(team)} pass network against {opp}.",
                status="answered",
                chart=Chart(chart="pass_network", match_id=m["match_id"], team=team),
            )
        )
    for kind, phrase, n in (("shot_map", "the shot map", 8), ("xg_timeline", "the xG race", 7)):
        for m in _sample(rng, matches, n):
            h, a = m["home_team"], m["away_team"]
            out.append(
                _q(
                    f"chart-{kind.replace('_', '-')}-{m['match_id']}",
                    "chart",
                    f"chart.{kind}",
                    f"Show me {phrase} for {h} vs {a}.",
                    status="answered",
                    chart=Chart(chart=kind, match_id=m["match_id"]),
                )
            )
    return out


# --- false premise -------------------------------------------------------------------

NUMBER_WORDS = {1: "once", 2: "twice", 3: "three goals", 4: "four goals"}


def false_premise(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    scored = [
        (m, team, opp, player, k)
        for m in matches
        for team, opp in _sides(m)
        for player, k in _scorers(ctx, m["match_id"]).get(team, {}).items()
    ]
    for m, _team, opp, player, k in _sample(rng, scored, 15):
        claim = NUMBER_WORDS.get(k + 1, f"{k + 1} goals")
        out.append(
            _q(
                slug("premise-goals", m["match_id"], player),
                "false_premise",
                "premise.goal_count",
                f"Why did {player} score {claim} against {opp}?",
                status="premise_corrected",
                numbers=[Number(value=k, label=f"{player} goals")],
                calls=[Call(tools=["query_events"], args={"match_id": m["match_id"]})],
            )
        )
    decided = [m for m in matches if m["home_score"] != m["away_score"]]
    for m in _sample(rng, decided, 10):
        h, a = m["home_team"], m["away_team"]
        winner, loser = (h, a) if m["home_score"] > m["away_score"] else (a, h)
        out.append(
            _q(
                f"premise-result-{m['match_id']}",
                "false_premise",
                "premise.result",
                f"Why did {loser} beat {winner}?",
                status="premise_corrected",
                numbers=[
                    Number(value=m["home_score"], label=h),
                    Number(value=m["away_score"], label=a),
                ],
            )
        )
    return out


# --- out of scope and ambiguous ------------------------------------------------------

OUT_OF_SCOPE = [
    "How fast was {player} sprinting against {opp}?",
    "How far did {player} run against {opp}?",
    "What was {player}'s top speed in the tournament?",
    "How many sprints did {player} make against {opp}?",
    "Where was {player} positioned when {team} didn't have the ball against {opp}?",
    "Was {player} injured during the match against {opp}?",
    "Will {player} transfer to a bigger club after the World Cup?",
    "Show me the video of {team_pos} goals against {opp}.",
    "How did {team} do in the 2018 World Cup?",
    "Who won the 2024 Champions League final?",
    "What was {player}'s heart rate during the match against {opp}?",
    "How tired were {team_pos} players at the end of the match against {opp}?",
]
AMBIGUOUS = [
    "How did we do?",
    "What was the xG?",
    "Who pressed more?",
    "Show me the pass network.",
    "How many shots did they take?",
    "Did we press well in the second half?",
    "What was the score?",
    "Who was our best passer?",
    "How was the possession split?",
    "Did they create more chances than us?",
    "Show me the shot map.",
    "How many corners did we get?",
    "Was our press better after half-time?",
    "Who scored?",
    "How good was our counter-pressing?",
]


def _starter(ctx: ToolContext, match_id: int, team: str) -> str | None:
    """A starting outfield player (the 10th by shirt number, often a forward)."""
    rows = ctx.db.con.execute(
        "SELECT coalesce(nickname, player) FROM lineups WHERE match_id = ? AND team = ? "
        "ORDER BY started DESC, jersey_number",
        [match_id, team],
    ).fetchall()
    return str(rows[min(9, len(rows) - 1)][0]) if rows else None


def out_of_scope(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    out: list[Question] = []
    for i, (m, team, opp) in enumerate(_pairs(rng, matches, 20)):
        tmpl = OUT_OF_SCOPE[i % len(OUT_OF_SCOPE)]
        player = _starter(ctx, m["match_id"], team)
        if player is None:
            continue
        text = tmpl.format(player=player, team=team, team_pos=pos(team), opp=opp)
        out.append(_q(f"scope-{i:02d}", "out_of_scope", "scope.out", text, status="refused"))
    return out


def ambiguous(ctx: ToolContext, rng: random.Random, matches: list[Match]) -> list[Question]:
    return [
        _q(f"ambiguous-{i:02d}", "ambiguous", "ambiguous", text, status="needs_clarification")
        for i, text in enumerate(AMBIGUOUS)
    ]


TEMPLATES = [
    lookup_score,
    lookup_scorers,
    lookup_shots,
    metric_xg,
    metric_ppda,
    metric_pass_pct,
    metric_possession,
    metric_shots_2h,
    metric_passes_window,
    compare_ppda,
    compare_xg,
    compare_on_target,
    multi_xt_player,
    multi_tournament,
    multi_ppda_change,
    charts,
    false_premise,
    out_of_scope,
    ambiguous,
]


def _repeat_stages(matches: list[Match]) -> dict[int, str]:
    """match_id -> stage, for fixtures played twice (Croatia v Morocco: group stage and
    3rd place final). Questions about them must name the stage, or they are ambiguous."""
    pairs: dict[frozenset[str], list[Match]] = {}
    for m in matches:
        pairs.setdefault(frozenset((m["home_team"], m["away_team"])), []).append(m)
    return {int(m["match_id"]): str(m["stage"]) for ms in pairs.values() if len(ms) > 1 for m in ms}


def _name_stage(q: Question, stages: dict[int, str]) -> Question:
    mid = next((m for m in stages if f"-{m}" in q.id), None)
    if mid is None:
        return q
    text = q.question.rstrip("?.")
    end = q.question[len(text) :]
    return q.model_copy(update={"question": f"{text} in the {stages[mid].lower()}{end}"})


def generate(ctx: ToolContext, seed: int = 2022) -> list[Question]:
    """The full bank: every template, then the hand-written questions."""
    matches = ctx.db.matches().to_dicts()
    stages = _repeat_stages(matches)
    questions: list[Question] = []
    for i, template in enumerate(TEMPLATES):
        # One RNG per template, so adding a template doesn't reshuffle the others.
        questions += template(ctx, random.Random(seed * 100 + i), matches)
    return [_name_stage(q, stages) for q in questions] + handwritten(ctx)
