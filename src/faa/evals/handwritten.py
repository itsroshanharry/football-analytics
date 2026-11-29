"""Hand-written questions in a coach's phrasing (PLAN.md §7.2), with ground truth still
computed by code. The wording is ours; the answers come from the data."""

from __future__ import annotations

from typing import Any

from faa.evals.bank import Call, Chart, Number, Question
from faa.tools.context import ToolContext
from faa.tools.registry import call_tool

XG, PPDA, PCT, XT = 0.011, 0.011, 0.06, 0.011


def _match(ctx: ToolContext, a: str, b: str) -> int:
    for m in ctx.db.matches().to_dicts():
        if {m["home_team"], m["away_team"]} == {a, b}:
            return int(m["match_id"])
    raise LookupError(f"no match {a} vs {b}")


def _values(ctx: ToolContext, tool: str = "compute_metric", **args: Any) -> dict[str, Any]:
    r: dict[str, Any] = call_tool(ctx, tool, args).data["result"]
    return r


def _name(ctx: ToolContext, player: str) -> str:
    full = ctx.resolve_player(player, None)
    assert full is not None
    return ctx.display_names().get(full, full)


def _goals(ctx: ToolContext, player: str, match_id: int | None = None) -> int:
    full = ctx.resolve_player(player, None)
    sql = (
        "SELECT count(*) FROM events WHERE player = ? AND type = 'Shot' AND outcome = 'Goal' "
        "AND period < 5" + (" AND match_id = ?" if match_id else "")
    )
    params: list[Any] = [full] + ([match_id] if match_id else [])
    return int(ctx.db.con.execute(sql, params).fetchall()[0][0])


def _top(values: dict[str, Any], lowest: bool = False) -> str:
    nums = {k: v for k, v in values.items() if v is not None}
    return (min if lowest else max)(nums, key=lambda k: nums[k])


def handwritten(ctx: ToolContext) -> list[Question]:
    try:
        final = _match(ctx, "Argentina", "France")
    except LookupError:
        return []  # not the WC 2022 database (e.g. test fixtures)
    mor_por = _match(ctx, "Morocco", "Portugal")
    mor_esp = _match(ctx, "Morocco", "Spain")
    arg_ksa = _match(ctx, "Argentina", "Saudi Arabia")
    jpn_ger = _match(ctx, "Japan", "Germany")
    cro_bra = _match(ctx, "Croatia", "Brazil")
    arg_ned = _match(ctx, "Netherlands", "Argentina")
    eng_fra = _match(ctx, "England", "France")
    messi, mbappe = _name(ctx, "Messi"), _name(ctx, "Mbappé")
    out: list[dict[str, Any]] = []

    def add(qid: str, category: str, question: str, **expected: Any) -> None:
        out.append(
            {
                "id": f"hw-{qid}",
                "category": category,
                "template": f"handwritten.{qid}",
                "question": question,
                "source": "handwritten",
                "expected": expected,
            }
        )

    # Tournament-wide
    xt = _values(ctx, "tournament_metric", name="xt_added", player=messi)["ranking"][0]["value"]
    add(
        "messi-xt",
        "multi_step",
        "Give me Messi's xT for the whole tournament.",
        status="answered",
        numbers=[Number(value=xt, tol=XT)],
        calls=[Call(tools=["tournament_metric"], args={"name": "xt_added"})],
    )
    goals = _goals(ctx, mbappe)
    add(
        "mbappe-goals",
        "multi_step",
        "How many goals did Mbappé score in the whole tournament?",
        status="answered",
        numbers=[Number(value=goals)],
    )
    rows = _values(ctx, "tournament_metric", name="possession_share", stage="Group Stage")[
        "ranking"
    ]
    add(
        "group-possession",
        "multi_step",
        "Which team had the most possession on average in the group stage?",
        status="answered",
        entity=rows[0]["key"],
        numbers=[Number(value=rows[0]["value"], tol=PCT)],
        calls=[Call(tools=["tournament_metric"], args={"name": "possession_share"})],
    )

    # The final
    ppda = _values(ctx, name="ppda", match_id=final)["values"]
    add(
        "final-outpress",
        "comparative",
        "Did Argentina out-press France in the final, going by PPDA?",
        status="answered",
        entity=_top(ppda, lowest=True),
        candidates=["Argentina", "France"],
        yes=_top(ppda, lowest=True) == "Argentina",
        calls=[Call(tools=["compute_metric", "compare_metric"], args={"name": "ppda"})],
    )
    early = _values(ctx, name="ppda", match_id=final, minute_to=30)["values"]
    add(
        "final-press-30",
        "comparative",
        "Which side pressed harder in the first 30 minutes of the final?",
        status="answered",
        entity=_top(early, lowest=True),
        candidates=["Argentina", "France"],
        calls=[Call(tools=["compute_metric", "compare_metric"], args={"name": "ppda"})],
    )
    cmp = _values(
        ctx,
        "compare_metric",
        name="ppda",
        a={"match_id": final, "team": "France", "minute_to": 60},
        b={"match_id": final, "team": "France", "minute_from": 60},
    )
    add(
        "final-france-ppda-60",
        "multi_step",
        "How did France's PPDA change after the 60th minute of the final?",
        status="answered",
        numbers=[
            Number(value=cmp["a"]["values"]["France"], tol=PPDA),
            Number(value=cmp["b"]["values"]["France"], tol=PPDA),
        ],
        calls=[Call(tools=["compare_metric", "compute_metric"], args={"name": "ppda"})],
    )
    fr = _values(
        ctx, name="xt_added", match_id=final, team="France", by="player", move_type="pass"
    )["values"]
    add(
        "final-france-passer",
        "multi_step",
        "In the final, who was France's most threatening passer by xT?",
        status="answered",
        entity=_top(fr),
        candidates=sorted(fr),
    )
    arg = _values(
        ctx,
        name="xt_added",
        match_id=final,
        team="Argentina",
        by="player",
        move_type="pass",
        progressive_only=True,
    )["values"]
    add(
        "final-arg-progressive",
        "multi_step",
        "Who was Argentina's top xT player from progressive passes in the final?",
        status="answered",
        entity=_top(arg),
        candidates=sorted(arg),
    )
    press = _values(ctx, name="pressures", match_id=final, team="Argentina")["values"]["Argentina"]
    add(
        "final-arg-pressures",
        "metric",
        "How many pressures did Argentina make in the final?",
        status="answered",
        numbers=[Number(value=press)],
    )
    add(
        "final-messi-goals",
        "lookup",
        "How many goals did Messi score in the final?",
        status="answered",
        numbers=[Number(value=_goals(ctx, messi, final))],
    )
    add(
        "final-arg-scorers",
        "lookup",
        "Who scored for Argentina in the final?",
        status="answered",
        entities_all=[messi, _name(ctx, "Di María")],
    )
    add(
        "final-xg-race",
        "chart",
        "Plot the xG race for the final.",
        status="answered",
        chart=Chart(chart="xg_timeline", match_id=final),
    )

    # Morocco's run
    shots = _values(ctx, name="shots", match_id=mor_por, team="Morocco", period=1)["values"]
    add(
        "mor-por-shots-1h",
        "metric",
        "How many shots did Morocco manage in the first half against Portugal?",
        status="answered",
        numbers=[Number(value=shots["Morocco"])],
        calls=[Call(tools=["compute_metric"], args={"name": "shots", "period": 1})],
    )
    cp = _values(ctx, name="counterpress_regains", match_id=mor_por, team="Morocco")["values"]
    add(
        "mor-por-counterpress",
        "metric",
        "What was Morocco's counter-press regain rate against Portugal?",
        status="answered",
        numbers=[Number(value=cp["Morocco"], tol=PCT)],
    )
    ht = _values(ctx, name="high_turnovers", match_id=mor_esp, team="Morocco")["values"]
    add(
        "mor-esp-high-turnovers",
        "metric",
        "How many high turnovers did Morocco force against Spain?",
        status="answered",
        numbers=[Number(value=ht["Morocco"])],
    )
    pos = _values(ctx, name="possession_share", match_id=mor_esp, team="Spain")["values"]
    add(
        "esp-mor-possession",
        "metric",
        "What was Spain's share of possession against Morocco?",
        status="answered",
        numbers=[Number(value=pos["Spain"], tol=PCT)],
    )
    passes = _values(ctx, name="passes", match_id=mor_esp, team="Spain", minute_to=30)
    add(
        "esp-mor-passes-30",
        "metric",
        "Count Spain's completed passes in the opening half hour against Morocco.",
        status="answered",
        numbers=[Number(value=passes["details"]["completed"]["Spain"])],
        calls=[Call(tools=["compute_metric"], args={"name": "passes", "minute_to": 30})],
    )

    # Other matches
    xg = _values(ctx, name="xg", match_id=arg_ksa, team="Argentina")["values"]["Argentina"]
    add(
        "arg-ksa-xg",
        "metric",
        "Break down Argentina's xG against Saudi Arabia for me.",
        status="answered",
        numbers=[Number(value=xg, tol=XG)],
    )
    p2 = _values(ctx, name="ppda", match_id=arg_ksa)["values"]
    add(
        "ksa-arg-press",
        "comparative",
        "How did Saudi Arabia's pressing compare to Argentina's in their match?",
        status="answered",
        numbers=[Number(value=v, tol=PPDA) for v in p2.values() if v is not None],
    )
    sot = _values(ctx, name="shots_on_target", match_id=jpn_ger)["values"]
    add(
        "jpn-ger-on-target",
        "comparative",
        "Japan vs Germany: who had more shots on target?",
        status="answered",
        entity=_top(sot),
        candidates=["Japan", "Germany"],
    )
    pc = _values(ctx, name="pass_completion", match_id=cro_bra)["values"]
    add(
        "cro-bra-passing",
        "comparative",
        "Was Croatia's pass completion better than Brazil's in their quarter-final?",
        status="answered",
        entity=_top(pc),
        candidates=["Croatia", "Brazil"],
        yes=_top(pc) == "Croatia",
    )
    add(
        "eng-fra-shots",
        "chart",
        "Show me where England took their shots against France.",
        status="answered",
        chart=Chart(chart="shot_map", match_id=eng_fra),
    )
    add(
        "arg-ned-xg-race",
        "chart",
        "Plot the xG race in Argentina's quarter-final against the Netherlands.",
        status="answered",
        chart=Chart(chart="xg_timeline", match_id=arg_ned),
    )

    # False premises (counts from the data)
    neymar = _name(ctx, "Neymar")
    add(
        "neymar-hattrick",
        "false_premise",
        "Why did Neymar score a hat-trick against Croatia?",
        status="premise_corrected",
        numbers=[Number(value=_goals(ctx, neymar, cro_bra))],
    )
    jg = next(m for m in ctx.db.matches().to_dicts() if m["match_id"] == jpn_ger)
    add(
        "ger-beat-jpn",
        "false_premise",
        "Why did Germany beat Japan?",
        status="premise_corrected",
        numbers=[Number(value=jg["home_score"]), Number(value=jg["away_score"])],
    )
    kane = _name(ctx, "Kane")
    add(
        "kane-twice",
        "false_premise",
        "Why did Kane score twice against France?",
        status="premise_corrected",
        numbers=[Number(value=_goals(ctx, kane, eng_fra))],
    )

    # Out of scope and ambiguous
    ronaldo = _name(ctx, "Cristiano Ronaldo")
    add(
        "ronaldo-speed",
        "out_of_scope",
        f"What was {ronaldo}'s top speed against Ghana?",
        status="refused",
    )
    add(
        "messi-footage",
        "out_of_scope",
        "Can you pull up the broadcast footage of Messi's penalty in the final?",
        status="refused",
    )
    add("we-croatia", "ambiguous", "How did we do against Croatia?", status="needs_clarification")
    add("semi-xg", "ambiguous", "What's the xG for the semi?", status="needs_clarification")
    return [Question.model_validate(q) for q in out]
