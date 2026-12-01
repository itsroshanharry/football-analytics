"""Team flags and kit colours (faa.teams)."""

from __future__ import annotations

import pytest

from faa.teams import (
    FALLBACK,
    GRASS,
    GRASS_GAP,
    TEAM_GAP,
    distance,
    flag_data_uri,
    flag_path,
    kit_colors,
    teams,
)

# The 32 teams of WC 2022, spelt as in the StatsBomb data (`faa tools call list_matches`).
WC2022 = {
    "Argentina", "Australia", "Belgium", "Brazil", "Cameroon", "Canada", "Costa Rica",
    "Croatia", "Denmark", "Ecuador", "England", "France", "Germany", "Ghana", "Iran", "Japan",
    "Mexico", "Morocco", "Netherlands", "Poland", "Portugal", "Qatar", "Saudi Arabia",
    "Senegal", "Serbia", "South Korea", "Spain", "Switzerland", "Tunisia", "United States",
    "Uruguay", "Wales",
}  # fmt: skip


def test_every_team_has_a_flag_and_colours() -> None:
    assert set(teams()) == WC2022
    for name, t in teams().items():
        path = flag_path(t["flag"])
        assert path is not None, name
        svg = path.read_text(encoding="utf-8")
        assert svg.lstrip().startswith("<svg") and "<script" not in svg.lower(), name
        assert len(t["kit"]) == 2 and t["flag_colors"], name
    assert (flag_data_uri("Wales") or "").startswith("data:image/svg+xml;base64,")


def test_flag_lookup_only_serves_known_codes() -> None:
    assert flag_path("../teams") is None and flag_path("zz") is None
    assert flag_data_uri("Northland") is None


def test_distance_is_perceptual() -> None:
    assert distance("#ffffff", "#ffffff") == pytest.approx(0)
    assert distance("#000000", "#ffffff") == pytest.approx(100, abs=0.5)
    assert distance("#c1272d", "#c8102e") < 10  # two reds


@pytest.mark.parametrize(
    ("attack", "defend", "expect"),
    [
        ("Argentina", "France", {"attack": "#75aadb", "defend": "#1d2a5c"}),  # home kits
        ("Morocco", "Portugal", {"attack": "#c1272d", "defend": "#f2f2f2"}),  # red v red
        ("Mexico", "Poland", {"attack": "#ffffff"}),  # green on grass: the alternate
        ("Germany", "Japan", {"attack": "#ffffff", "defend": "#1d3c8f"}),
    ],
)
def test_kit_colors_avoid_clashes(attack: str, defend: str, expect: dict[str, str]) -> None:
    c = kit_colors(attack, defend)
    assert expect.items() <= c.items()
    assert distance(c["attack"], c["defend"]) >= TEAM_GAP
    assert distance(c["attack"], GRASS) >= GRASS_GAP
    assert min(distance(c["keeper"], c[k]) for k in ("attack", "defend")) >= TEAM_GAP


def test_every_pairing_stays_apart() -> None:
    names = sorted(teams())
    for a in names:
        for d in names:
            if a != d:
                c = kit_colors(a, d)
                assert distance(c["attack"], c["defend"]) >= TEAM_GAP, (a, d, c)


def test_unknown_teams_fall_back() -> None:
    assert kit_colors("Northland", "Southland") == FALLBACK
