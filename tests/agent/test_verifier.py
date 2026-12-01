"""The verifier blocks numbers that no tool returned (hand-checked cases)."""

from decimal import Decimal

from faa.agent.verifier import tool_numbers, verify

TOOLS = [
    {
        "result": {"values": {"Argentina": 3.106, "France": 2.2325}},
        "provenance": {"n_event_ids": 30},
    },
    {"result": {"rows": [{"minute": 22, "outcome": "Goal", "xg": 0.8309}, {"minute": 107}]}},
    {"result": {"values": {"Argentina": 20, "France": 10}, "pct": 54.9}},
]


def test_supported_numbers_with_display_rounding() -> None:
    r = verify(
        ["Argentina had 3.11 xG (3.1 rounded) to France's 2.23, from 20 shots to 10."], TOOLS
    )
    assert r.ok and r.checked == ["3.11", "3.1", "2.23", "20", "10"]


def test_injected_wrong_number_is_blocked() -> None:
    r = verify(["Argentina had 3.4 xG and 21 shots."], TOOLS)
    assert not r.ok
    assert r.unsupported == ["3.4", "21"]
    assert "3.4" in r.feedback()


def test_arithmetic_is_not_allowed() -> None:
    # 20 + 10 = 30 total shots is a sum the tools never returned (n_event_ids is 30 here,
    # so use a sum that isn't anywhere): 3.106 + 2.2325 = 5.34
    r = verify(["The match had 5.34 xG in total."], TOOLS)
    assert r.unsupported == ["5.34"]


def test_match_clock_minutes_and_question_numbers() -> None:
    assert verify(["Messi scored in the 23rd... at 23' and 108'."], TOOLS).ok  # 22+1, 107+1
    assert not verify(["He scored at 25'."], TOOLS).ok
    assert verify(
        ["In the first 30 minutes ..."], TOOLS, question="What happened in the first 30 minutes?"
    ).ok


def test_number_words_are_checked() -> None:
    assert not verify(["Kane scored twice."], [{"goals": 1}]).ok
    assert verify(["Argentina scored three goals"], [{"goals": 3}]).ok
    assert verify(["One of the best finals."], []).ok  # "one" is not treated as a count


def test_ids_and_booleans_are_not_numbers() -> None:
    assert verify(["See event 545c2c84-018f-4570-a01c-753823feaeac."], []).checked == []
    assert tool_numbers({"flag": True, "n": 3}) == {Decimal(3)}


def test_ordinals_are_checked() -> None:
    assert verify(["He scored in the 23rd minute."], TOOLS).ok  # 22 + 1
    assert not verify(["He scored in the 25th minute."], TOOLS).ok


PPDA = {
    "result": {
        "metric": "ppda",
        "values": {"Argentina": 9.77, "France": 11.73},
        "details": {"counts": {"Argentina": {"opponent_passes": 420, "defensive_actions": 43}}},
        "leader": {"highest": "France", "lowest": "Argentina", "most_intense_press": "Argentina"},
    }
}
XT = {
    "result": {
        "values": {"Gonzalo Montiel": 0.1203, "Lionel Messi": 0.0951},
        "details": {"top_moves": [{"player": "Lionel Messi", "location_x": 120.0, "xt": 0.05}]},
    }
}


def test_coordinates_do_not_support_numbers() -> None:
    # The pitch is 120 long; that is not a pass count (FINDINGS A6).
    r = verify(["Messi added 0.1 xT from 120 progressive passes."], [XT])
    assert r.unsupported == ["120"]
    assert tool_numbers({"location_x": 120.0, "end_y": 40, "n": 3}) == {Decimal(3)}


def test_numbers_must_belong_to_the_name_beside_them() -> None:
    assert verify(["Argentina 9.77 vs France 11.73."], [PPDA]).ok
    assert verify(["PPDA was 9.77 for Argentina and 11.73 for France."], [PPDA]).ok
    assert verify(["France managed only 2.23 xG to Argentina's 3.11."], TOOLS).ok
    r = verify(["Argentina 11.73, France 9.77."], [PPDA])
    assert not r.ok and r.unsupported == []
    assert [m.split()[0] for m in r.misattributed] == ["11.73", "9.77"]
    assert "wrong team or player" in r.feedback()


def test_attribution_uses_surnames_and_rows() -> None:
    assert verify(["Montiel led with 0.12 xT; Messi had 0.10."], [XT]).ok
    assert not verify(["Messi led with 0.12 xT."], [XT]).ok
    assert verify(["Messi's best move was worth 0.05 xT."], [XT]).ok  # row with player field


def test_unowned_values_and_unknown_names_pass() -> None:
    # 30 is also in the question (no owner), so it can sit next to any name.
    assert verify(["Argentina in the first 30 minutes."], TOOLS, question="first 30 minutes").ok
    assert verify(["Messi scored at 23'."], TOOLS).ok  # Messi is not in these results
    goals = {"rows": [{"minute": 79, "team": "France", "player": "Kylian Mbappé"}]}
    # Minutes are times, not quantities owned by the nearest name (real answer, FINDINGS A11).
    assert verify(["Mbappé scored for France against Argentina in the 80' minute."], [goals]).ok


def test_reversed_pressing_claim_is_rejected() -> None:
    r = verify(["France pressed more intensely (PPDA 11.73 vs 9.77)."], [PPDA])
    assert not r.ok and r.contradictions
    assert "Argentina pressed most intensely" in r.feedback()
    assert verify(["Argentina pressed more intensely than France (9.77 vs 11.73)."], [PPDA]).ok


def test_false_alarms_from_the_first_eval_run() -> None:
    """Each sentence was a correct answer the verifier rejected in eval run 1 (FINDINGS A16)."""
    belgium = {"result": {"values": {"Belgium": 21.39, "Croatia": 19.78}}}
    assert verify(["Belgium's PPDA against Croatia was 21.39."], [belgium]).ok  # subject
    summary = {
        "result": {"stage": "Round of 16", "score": {"England": 3, "Senegal": 0}},
    }
    assert verify(["England won the Round of 16 match 3\u20130."], [summary]).ok  # stage, scoreline
    change = {"result": {"differences": [{"key": "Ecuador", "a": 18.13, "b": 10.18,
                                          "b_minus_a": -7.95, "pct_change": -43.8}]}}  # fmt: skip
    text = ["Ecuador's PPDA fell by 7.95 (43.8%) after the 60th minute."]
    assert verify(text, [change], question="after the 60th minute").ok
    assert not verify(["Which two teams do you mean?"], []).ok
    assert verify(["Which two teams do you mean?"], [], number_words=False).ok


def test_attribution_accepts_any_earlier_name_and_decimal_pairs() -> None:
    """Two correct answers the stricter first-mention rule would have rejected (run-1 replay)."""
    shots = {"result": {"rows": [{"player": "Nicolás Tagliafico", "team": "Argentina", "xg": 0.49}],
                        "values": {"Argentina": 2.34}}}  # fmt: skip
    text = ["Argentina's remaining shots included Nicolás Tagliafico at 0.49 xG."]
    assert verify(text, [shots]).ok
    xg = {"result": {"values": {"South Korea": 1.44, "Ghana": 1.23}}}
    assert verify(["South Korea had higher xG (1.44-1.23)."], [xg]).ok
    assert not verify(["Ghana 1.44, South Korea 1.23."], [xg]).ok  # still caught


def test_a_name_after_the_number_needs_for_or_by() -> None:
    """Run-2 false alarm: 21.33 is Morocco's, not Portugal's."""
    change = {"result": {"a": {"values": {"Morocco": 50.0}}, "b": {"values": {"Morocco": 21.33}}},
              "teams": {"home_team": "Morocco", "away_team": "Portugal"}}  # fmt: skip
    text = "Morocco's PPDA fell from 50.0 to 21.33 after it against Portugal."
    assert verify([text], [change]).ok
    ppda = {"result": {"values": {"Argentina": 9.77, "France": 11.73}}}
    assert verify(["PPDA was 9.77 for Argentina and 11.73 for France."], [ppda]).ok
    assert not verify(["PPDA was 11.73 for Argentina and 9.77 for France."], [ppda]).ok


def test_false_alarms_from_the_cache_warm_up() -> None:
    """Two verified-correct drafts were withheld: "1,085" read as 1 and 085, and the 90
    in "per-90" read as a claim (2026-12-01)."""
    window_a = {"values": {"France": 0.1733}, "per_90": {"France": 0.21}}
    window_b = {"values": {"France": 2.0592}, "per_90": {"France": 3.71}}
    tools = [
        {"result": {"rows": [{"key": "Morocco", "value": 1085, "matches": 7}]}},
        {"result": {"a": window_a, "b": window_b}},
    ]
    text = (
        "Morocco recorded 1,085 pressures in 7 matches. France rose from 0.17 to 2.06; "
        "per-90 rates 0.21 vs 3.71 (per 90 minutes, p90, xG/90)."
    )
    r = verify([text], tools)
    assert r.ok, r.unsupported
    assert verify(["Morocco recorded 1,086 pressures."], tools).unsupported == ["1,086"]
    # A list without spaces is still two numbers, each checked.
    assert verify(["Periods 5,6 had 7 matches."], tools).unsupported == ["5", "6"]
    # A real 90 (not a unit) is still checked.
    assert verify(["Morocco won 90 duels."], tools).unsupported == ["90"]
