"""Competition/match catalogue checks (used to confirm product scope, PLAN.md §6.1).

The summarising functions are pure and take StatsBomb `competitions.json` /
`matches/<comp>/<season>.json` records as plain dicts. Fetching is separate.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

Record = Mapping[str, Any]


@dataclass(frozen=True)
class CompetitionSeason:
    competition_id: int
    season_id: int
    competition_name: str
    season_name: str
    gender: str
    has_360: bool


@dataclass(frozen=True)
class MatchCoverage:
    competition_id: int
    season_id: int
    n_matches: int
    n_with_360: int
    stages: dict[str, int]
    first_date: str | None
    last_date: str | None

    @property
    def full_360(self) -> bool:
        return self.n_matches > 0 and self.n_with_360 == self.n_matches


def find_competition_season(
    competitions: Iterable[Record], competition_name: str, season_name: str
) -> CompetitionSeason:
    """Look up one competition-season by name. Raises if missing or ambiguous."""
    hits = [
        c
        for c in competitions
        if c["competition_name"] == competition_name and c["season_name"] == season_name
    ]
    if len(hits) != 1:
        raise LookupError(
            f"Expected exactly one '{competition_name}' {season_name}, found {len(hits)}"
        )
    c = hits[0]
    return CompetitionSeason(
        competition_id=int(c["competition_id"]),
        season_id=int(c["season_id"]),
        competition_name=str(c["competition_name"]),
        season_name=str(c["season_name"]),
        gender=str(c.get("competition_gender", "")),
        has_360=c.get("match_available_360") is not None,
    )


def summarise_matches(competition_id: int, season_id: int, matches: list[Record]) -> MatchCoverage:
    """Match count, 360 availability and stage breakdown for one competition-season."""
    stages = Counter(str(m["competition_stage"]["name"]) for m in matches)
    dates = sorted(str(m["match_date"]) for m in matches)
    return MatchCoverage(
        competition_id=competition_id,
        season_id=season_id,
        n_matches=len(matches),
        n_with_360=sum(1 for m in matches if m.get("match_status_360") == "available"),
        stages=dict(stages),
        first_date=dates[0] if dates else None,
        last_date=dates[-1] if dates else None,
    )


def fetch_coverage(competition_id: int, season_id: int) -> MatchCoverage:
    """Fetch the match list from StatsBomb open data (network) and summarise it."""
    from statsbombpy import sb

    raw = sb.matches(competition_id=competition_id, season_id=season_id, fmt="dict")
    matches = list(raw.values()) if isinstance(raw, dict) else list(raw)
    return summarise_matches(competition_id, season_id, matches)
