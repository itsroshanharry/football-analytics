from typing import Any

import pytest

from faa.ingest.catalog import find_competition_season, summarise_matches

COMPETITIONS = [
    {
        "competition_id": 43,
        "season_id": 106,
        "competition_name": "FIFA World Cup",
        "season_name": "2022",
        "competition_gender": "male",
        "match_available_360": "2026-05-04T01:53:40",
    },
    {
        "competition_id": 43,
        "season_id": 3,
        "competition_name": "FIFA World Cup",
        "season_name": "2018",
        "competition_gender": "male",
        "match_available_360": None,
    },
]


def _match(stage: str, date: str, status_360: str = "available") -> dict[str, Any]:
    return {
        "competition_stage": {"name": stage},
        "match_date": date,
        "match_status_360": status_360,
    }


def test_find_competition_season() -> None:
    cs = find_competition_season(COMPETITIONS, "FIFA World Cup", "2022")
    assert (cs.competition_id, cs.season_id, cs.has_360) == (43, 106, True)
    assert find_competition_season(COMPETITIONS, "FIFA World Cup", "2018").has_360 is False


def test_find_competition_season_missing_raises() -> None:
    with pytest.raises(LookupError):
        find_competition_season(COMPETITIONS, "FIFA World Cup", "2026")


def test_summarise_matches() -> None:
    matches = [
        _match("Group Stage", "2022-11-21"),
        _match("Group Stage", "2022-11-20"),
        _match("Final", "2022-12-18", status_360="scheduled"),
    ]
    cov = summarise_matches(43, 106, matches)
    assert cov.n_matches == 3
    assert cov.n_with_360 == 2
    assert cov.full_360 is False
    assert cov.stages == {"Group Stage": 2, "Final": 1}
    assert (cov.first_date, cov.last_date) == ("2022-11-20", "2022-12-18")


def test_summarise_empty() -> None:
    cov = summarise_matches(1, 1, [])
    assert cov.n_matches == 0
    assert cov.full_360 is False
    assert cov.first_date is None


@pytest.mark.network
def test_wc2022_coverage_live() -> None:
    from faa.ingest.catalog import fetch_coverage

    cov = fetch_coverage(43, 106)
    assert cov.n_matches == 64
    assert cov.full_360
