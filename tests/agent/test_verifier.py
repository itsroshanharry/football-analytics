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
