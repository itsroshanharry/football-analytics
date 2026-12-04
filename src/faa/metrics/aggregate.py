"""Combine metric results: the difference between two windows, and tournament totals.

This is arithmetic the LLM must never do itself (CLAUDE.md rule 1), so it lives here as
pure functions over `MetricResult`s, with tests. The tools compute the per-match
results; these functions only combine them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import polars as pl

from faa.metrics.core import EventFilter, MetricResult, apply_filter

# How each metric combines across matches.
SUMMED = frozenset(
    {
        "shots", "shots_on_target", "goals", "xg", "passes", "pressures", "high_turnovers",
        "xt_added", "box_entries", "offsides",
    }
)  # fmt: skip
# Ratio of summed counts.
POOLED = frozenset(
    {"ppda", "pass_completion", "counterpress_regains", "box_entries_per_possession"}
)
AVERAGED = frozenset({"possession_share"})  # mean of per-match values
TOURNAMENT_METRICS = SUMMED | POOLED | AVERAGED
# Pooled from another metric's results: pass completion from `passes` (attempted and
# completed), box entries per possession from `box_entries` (entries and possessions).
COMPUTED_FROM = {"pass_completion": "passes", "box_entries_per_possession": "box_entries"}
# Metrics where a lower value means more of the thing (rank 1 = lowest).
LOWER_IS_MORE = frozenset({"ppda"})


def _num(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def leader(metric: str, values: Mapping[str, Any]) -> dict[str, str] | None:
    """Which key is highest and lowest, plus the football reading where the direction is
    easy to get backwards (PPDA: lowest = most intense press). None if < 2 numbers."""
    nums = {k: v for k, v in values.items() if _num(v)}
    if len(nums) < 2 or len(set(nums.values())) == 1:
        return None
    hi, lo = max(nums, key=lambda k: nums[k]), min(nums, key=lambda k: nums[k])
    out = {"highest": hi, "lowest": lo}
    if metric == "ppda":
        out["most_intense_press"] = lo
    return out


def differences(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[dict[str, Any]]:
    """`b - a` for every key with a number on both sides (e.g. each team, before vs after).
    If the sides share no key but each has exactly one (Argentina vs France), compare
    those two. `pct_change` is relative to `a`; None when `a` is 0."""
    pairs = [(k, k) for k in a if k in b]
    if not pairs and len(a) == 1 and len(b) == 1:
        pairs = [(next(iter(a)), next(iter(b)))]
    out = []
    for ka, kb in pairs:
        va, vb = a[ka], b[kb]
        if not (_num(va) and _num(vb)):
            continue
        row: dict[str, Any] = {"key": ka} if ka == kb else {"a_key": ka, "b_key": kb}
        row |= {
            "a": va,
            "b": vb,
            "b_minus_a": round(vb - va, 4),
            "pct_change": round(100 * (vb - va) / va, 1) if va else None,
        }
        out.append(row)
    return out


def window_minutes(events: pl.DataFrame, f: EventFilter) -> int:
    """How many match minutes the filter's time window covers (period and minute filters
    only). It starts at `minute_from` (else the first event) and ends at `minute_to` - 1
    (else, or if earlier, the last event). 0 if the window has no events."""
    time_only = EventFilter(f.match_id, None, None, f.period, f.minute_from, f.minute_to)
    minutes = apply_filter(events, time_only)["minute"]
    if minutes.is_empty():
        return 0
    first, last = int(minutes.min()), int(minutes.max())  # type: ignore[arg-type]
    lo = f.minute_from if f.minute_from is not None else first
    hi = min(f.minute_to - 1, last) if f.minute_to is not None else last
    return hi - lo + 1


def per_90(values: Mapping[str, Any], minutes: int) -> dict[str, float | None]:
    """Counts scaled to 90 minutes, so windows of different length compare fairly."""
    return {
        k: round(90 * v / minutes, 2) if _num(v) and minutes else None for k, v in values.items()
    }


def _pooled_value(metric: str, results: Sequence[MetricResult], key: str) -> float | None:
    if metric == "ppda":
        counts = [r.details["counts"][key] for r in results if key in r.details.get("counts", {})]
        passes = sum(c["opponent_passes"] for c in counts)
        actions = sum(c["defensive_actions"] for c in counts)
        return round(passes / actions, 2) if actions else None
    if metric == "pass_completion":  # results are `passes` results
        attempted = sum(r.values.get(key) or 0 for r in results)
        completed = sum(r.details["completed"].get(key) or 0 for r in results)
        return round(100 * completed / attempted, 1) if attempted else None
    if metric == "counterpress_regains":
        losses = sum(r.details["losses"].get(key, 0) for r in results)
        regains = sum(r.details["regains"].get(key, 0) for r in results)
        return round(100 * regains / losses, 1) if losses else None
    if metric == "box_entries_per_possession":  # results are `box_entries` results
        entries = sum(r.values.get(key) or 0 for r in results)
        spells = sum(r.details["possessions"].get(key, 0) for r in results)
        return round(entries / spells, 2) if spells else None
    raise ValueError(f"{metric} is not pooled")


def tournament_table(
    metric: str,
    results: Sequence[MetricResult],
    appearances: Mapping[str, int] | None = None,
) -> list[dict[str, Any]]:
    """One row per key (team or player) across many per-match results, ranked.

    - summed metrics: `value` is the total; `per_match` is total / matches. `matches` is
      the number of results that have the key, or `appearances[key]` when given (a
      player's matches played, which include matches where they had none of the events).
    - pooled ratios (PPDA, pass completion, counter-press regains, box entries per
      possession): `value` is the ratio of the summed counts, not a mean of match ratios.
    - possession share: `value` is the mean of the per-match shares.

    Rank 1 is the highest value, except where lower means more (PPDA).
    """
    if metric not in TOURNAMENT_METRICS:
        raise ValueError(f"{metric} cannot be combined across matches")
    matches: dict[str, list[MetricResult]] = {}
    for r in results:
        for k in r.values:
            matches.setdefault(k, []).append(r)
    rows = []
    for key, rs in matches.items():
        n = max(len(rs), (appearances or {}).get(key, 0))
        row: dict[str, Any] = {"key": key, "matches": n}
        if metric in SUMMED:
            total = sum(r.values[key] or 0 for r in rs)
            row["value"] = round(total, 4)
            row["per_match"] = round(total / n, 4)
        elif metric in POOLED:
            row["value"] = _pooled_value(metric, rs, key)
        else:
            vals = [float(v) for r in rs if _num(v := r.values[key]) and v is not None]
            row["value"] = round(sum(vals) / len(vals), 1) if vals else None
        rows.append(row)
    sign = 1 if metric in LOWER_IS_MORE else -1
    rows.sort(key=lambda r: (r["value"] is None, sign * (r["value"] or 0), r["key"]))
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    return rows
