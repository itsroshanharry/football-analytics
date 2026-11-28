from faa.agent.numbers import extract_numbers, unsupported_numbers


def test_extract_numbers_ignores_ids_and_normalises() -> None:
    text = "Spain had 7.0 shots and 0.85 xG in 2022 (event ab12-3c, match 3857258)"
    assert extract_numbers(text) == {"7", "0.85", "2022", "3857258"}


def test_unsupported_numbers() -> None:
    assert unsupported_numbers("They had 7 shots, 3 on target", '{"value": 7}') == {"3"}
    assert unsupported_numbers("A 1-1 draw", '{"home_score": 1, "away_score": 1}') == set()
