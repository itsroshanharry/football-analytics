"""Assemble the post-match report (PLAN.md §6.6) from the analyst tools.

Every number and chart comes from the tool registry, the same tested code the agent
uses, so the report carries the same provenance (tool, parameters, event IDs). The
only LLM part is the optional narrative (`faa.report.narrative`), written from these
numbers and verified.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from faa.tools.context import ToolContext
from faa.tools.registry import call_tool
from faa.viz.charts import clock_minute

XT_TOP = 5  # top performers per team


@dataclass
class Chart:
    title: str
    png: bytes


@dataclass
class Evidence:
    tool: str
    params: dict[str, Any]
    n_event_ids: int


@dataclass
class Section:
    id: str
    title: str
    tables: list[dict[str, Any]] = field(default_factory=list)  # {"columns", "rows", "caption"}
    charts: list[Chart] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Narrative:
    text: str | None  # None when it could not be verified (then it is left out)
    key_numbers: list[dict[str, str]]
    verified: bool
    model: str | None
    attempts: int
    cost_usd: float | None
    note: str = ""


@dataclass
class Report:
    match: dict[str, Any]
    sections: list[Section]
    facts: dict[str, Any]  # the compact numbers the narrative may use
    tool_outputs: list[dict[str, Any]]  # what the narrative is verified against
    narrative: Narrative | None = None
    build_seconds: float = 0.0


class _Collector:
    """Calls tools and keeps their outputs and provenance for the section."""

    def __init__(self, ctx: ToolContext) -> None:
        self.ctx = ctx
        self.outputs: list[dict[str, Any]] = []

    def call(self, section: Section, tool: str, **args: Any) -> dict[str, Any]:
        out = call_tool(self.ctx, tool, args)
        self.outputs.append(out.data)
        prov = out.data["provenance"]
        section.evidence.append(Evidence(tool, prov["params"], prov.get("n_event_ids", 0)))
        if out.png:
            section.charts.append(Chart(out.data["result"]["title"], out.png))
        result: dict[str, Any] = out.data["result"]
        return result


def _fmt(v: Any, places: int = 2) -> Any:
    return round(v, places) if isinstance(v, float) else v


def build_report(ctx: ToolContext, match_id: int) -> Report:
    """Every section for one match, without the narrative (see narrative.write)."""
    started = time.perf_counter()
    c = _Collector(ctx)
    m = ctx.match(match_id)
    home, away = m["home_team"], m["away_team"]
    teams = [home, away]

    # 1. Headline
    head = Section("headline", "Headline")
    summary = c.call(head, "get_match_summary", match_id=match_id)
    stats = summary["stats"]
    rows = [
        ["Goals", stats[home]["goals"], stats[away]["goals"]],
        ["Shots", stats[home]["shots"], stats[away]["shots"]],
        ["Shots on target", stats[home]["shots_on_target"], stats[away]["shots_on_target"]],
        ["xG (our model)", _fmt(stats[home]["xg"]), _fmt(stats[away]["xg"])],
        ["xG (StatsBomb)", _fmt(stats[home]["xg_statsbomb"]), _fmt(stats[away]["xg_statsbomb"])],
        [
            "Possession (pass share, %)",
            stats[home]["possession_share"],
            stats[away]["possession_share"],
        ],
        ["Pass completion (%)", stats[home]["pass_completion"], stats[away]["pass_completion"]],
    ]
    head.tables.append({"columns": ["", home, away], "rows": rows})
    goals = [
        {"clock_minute": clock_minute(g["minute"]), "team": g["team"], "player": g["player"],
         "kind": g["kind"]}
        for g in summary["goals"]
    ]  # fmt: skip
    if goals:
        head.tables.append(
            {
                "columns": ["Minute", "Team", "Scorer", "Type"],
                "rows": [
                    [f"{g['clock_minute']}'", g["team"], g["player"], g["kind"]] for g in goals
                ],
                "caption": "Goals (normal and extra time; shootouts excluded)",
            }
        )

    # 2. Chances
    chances = Section("chances", "Chances: xG race and shot map")
    c.call(chances, "make_chart", chart="xg_timeline", match_id=match_id)
    c.call(chances, "make_chart", chart="shot_map", match_id=match_id)

    # 3. Pass networks
    networks = Section("passing", "Pass networks (until the first substitution)")
    for team in teams:
        c.call(networks, "make_chart", chart="pass_network", match_id=match_id, team=team)

    # 4. Pressing
    pressing = Section("pressing", "Pressing")
    ppda = c.call(pressing, "compute_metric", name="ppda", match_id=match_id)
    pressures = c.call(pressing, "compute_metric", name="pressures", match_id=match_id)
    regains = c.call(pressing, "compute_metric", name="counterpress_regains", match_id=match_id)
    turnovers = c.call(pressing, "compute_metric", name="high_turnovers", match_id=match_id)
    pressing.tables.append(
        {
            "columns": ["", home, away],
            "rows": [
                ["PPDA (lower = more intense press)", ppda["values"][home], ppda["values"][away]],
                ["Pressures", pressures["values"][home], pressures["values"][away]],
                ["Counter-press regains (%, within 5 s)", regains["values"][home], regains["values"][away]],  # noqa: E501
                ["High turnovers (ball wins, x ≥ 80)", turnovers["values"][home], turnovers["values"][away]],  # noqa: E501
                ["High turnovers ending in a shot", turnovers["details"]["ending_in_shot"][home],
                 turnovers["details"]["ending_in_shot"][away]],
            ],
        }
    )  # fmt: skip
    for team in teams:
        c.call(pressing, "make_chart", chart="pressure_heatmap", match_id=match_id, team=team)

    # 5. Set pieces
    set_pieces = Section("set_pieces", "Set pieces")
    sp: dict[str, dict[str, dict[str, Any]]] = {}
    for kind in ("corner", "free_kick"):
        for team in teams:
            r = c.call(set_pieces, "compute_metric", name="set_pieces", match_id=match_id,
                       team=team, kind=kind)  # fmt: skip
            sp.setdefault(kind, {})[team] = r["details"]["totals"]
    set_pieces.tables.append(
        {
            "columns": ["", "Team", "Taken", "Led to a shot", "Shots", "xG", "Goals"],
            "rows": [
                [label, team, t["count"], t["led_to_shot"], t["shots"], _fmt(t["xg"]), t["goals"]]
                for kind, label in (("corner", "Corners"), ("free_kick", "Attacking free kicks"))
                for team, t in sp[kind].items()
            ],
        }
    )

    # 6. Top performers by xT
    top = Section("performers", "Top performers by expected threat (xT)")
    xt_top: dict[str, list[tuple[str, float]]] = {}
    for team in teams:
        r = c.call(
            top, "compute_metric", name="xt_added", match_id=match_id, team=team, by="player"
        )
        ranked = sorted(
            ((p, v) for p, v in r["values"].items() if v is not None), key=lambda kv: -kv[1]
        )
        xt_top[team] = ranked[:XT_TOP]
    top.tables.append(
        {
            "columns": ["Team", "Player", "xT added (successful open-play passes and carries)"],
            "rows": [[team, p, _fmt(v, 3)] for team in teams for p, v in xt_top[team]],
        }
    )

    facts = {
        "match": {"home_team": home, "away_team": away, "stage": m["stage"],
                  "date": str(m["match_date"]), "score": summary["score"]},
        "goals": goals,
        "stats": {t: {k: stats[t][k] for k in ("shots", "shots_on_target", "xg",
                                                  "possession_share", "pass_completion")}
                  for t in teams},
        "pressing": {t: {"ppda": ppda["values"][t], "pressures": pressures["values"][t],
                         "counterpress_regain_pct": regains["values"][t],
                         "high_turnovers": turnovers["values"][t]} for t in teams},
        "ppda_most_intense_press": (ppda.get("leader") or {}).get("most_intense_press"),
        "set_pieces": sp,
        "top_xt": {t: [{"player": p, "xt": v} for p, v in xt_top[t]] for t in teams},
    }  # fmt: skip
    sections = [head, chances, networks, pressing, set_pieces, top]
    return Report(
        match=m,
        sections=sections,
        facts=facts,
        tool_outputs=c.outputs,
        build_seconds=round(time.perf_counter() - started, 2),
    )
