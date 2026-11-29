"""Shared state for tool calls: read-only data access, name resolution, size caps and
provenance.

Every tool response is `{"result": ..., "provenance": ...}`. Provenance holds the tool
name, the validated parameters, the StatsBomb event IDs behind the result (capped, with
a handle to page through the rest) and row counts (CLAUDE.md rule 2).
"""

from __future__ import annotations

import difflib
import hashlib
import json
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from faa.db import AnalystDB
from faa.metrics.core import MetricResult
from faa.models.xt.fit import XTGrid

MAX_EVENT_IDS = 100  # event IDs inlined in one response
MAX_LIST_ITEMS = 100  # any list inside a result
MAX_GET_EVENTS = 50  # events returned by one get_events call
EVENTS_CACHE_MATCHES = 8  # match event frames kept in memory
MEMO_RESULTS = 2048  # metric results kept (small; lets tournament calls repeat fast)


class ToolError(Exception):
    """A problem the caller can fix (bad name, missing team, unknown option). The message
    is written for the agent: it says what was wrong and what is valid."""


@dataclass
class ToolOutput:
    data: dict[str, Any]
    png: bytes | None = None  # charts only


@dataclass
class ToolContext:
    db: AnalystDB
    grid: XTGrid | None
    charts_dir: Path
    handles: dict[str, list[str]] = field(default_factory=dict)
    _events: OrderedDict[int, pl.DataFrame] = field(default_factory=OrderedDict)
    _display: dict[str, str] | None = None
    _memo: OrderedDict[str, MetricResult] = field(default_factory=OrderedDict)

    @classmethod
    def from_settings(cls) -> ToolContext:
        from faa.config import REPO_ROOT, get_settings

        s = get_settings()
        grid_path = REPO_ROOT / "artifacts" / "xt" / "grid.json"
        grid = (
            XTGrid.from_dict(json.loads(grid_path.read_text(encoding="utf-8")))
            if grid_path.exists()
            else None
        )
        return cls(AnalystDB(s.analyst_db_path), grid, s.data_dir / "charts")

    # --- data -----------------------------------------------------------------------

    def match(self, match_id: int) -> dict[str, Any]:
        try:
            return self.db.match(match_id)
        except LookupError as e:
            raise ToolError(
                f"Unknown match_id {match_id}. Use list_matches to find match IDs."
            ) from e

    def events(self, match_id: int) -> pl.DataFrame:
        if match_id not in self._events:
            self.match(match_id)  # validates the id
            self._events[match_id] = self.db.events(match_id)
            while len(self._events) > EVENTS_CACHE_MATCHES:
                self._events.popitem(last=False)
        self._events.move_to_end(match_id)
        return self._events[match_id]

    def memo(self, key: str, compute: Callable[[], MetricResult]) -> MetricResult:
        """A metric result cached by key (metric, filter, options). The data is read-only,
        so results never go stale."""
        if key not in self._memo:
            self._memo[key] = compute()
            while len(self._memo) > MEMO_RESULTS:
                self._memo.popitem(last=False)
        self._memo.move_to_end(key)
        return self._memo[key]

    # --- names ----------------------------------------------------------------------

    def display_names(self) -> dict[str, str]:
        """Full StatsBomb name -> common name, for every player with a lineup nickname."""
        if self._display is None:
            rows = self.db.con.execute(
                "SELECT DISTINCT player, nickname FROM lineups WHERE nickname IS NOT NULL"
            ).fetchall()
            self._display = {str(full): str(nick) for full, nick in rows}
        return self._display

    def teams(self, match_id: int | None) -> list[str]:
        if match_id is not None:
            m = self.match(match_id)
            return [m["home_team"], m["away_team"]]
        return [
            r[0] for r in self.db.con.execute("SELECT team FROM teams ORDER BY team").fetchall()
        ]

    def resolve_team(self, name: str | None, match_id: int | None) -> str | None:
        if name is None:
            return None
        valid = self.teams(match_id)
        for t in valid:
            if t.lower() == name.strip().lower():
                return t
        where = f"match {match_id}" if match_id is not None else "WC 2022"
        close = difflib.get_close_matches(name, valid, n=3, cutoff=0.5)
        hint = f" Did you mean {close}?" if close else ""
        raise ToolError(f"Team {name!r} is not in {where}. Valid teams: {valid}.{hint}")

    def resolve_player(self, name: str | None, match_id: int | None) -> str | None:
        """Accept StatsBomb's full name or the common name ("Lionel Messi"); return the
        full name used in events."""
        if name is None:
            return None
        sql = "SELECT DISTINCT player, coalesce(nickname, player) FROM lineups"
        rows = self.db.con.execute(
            sql + (" WHERE match_id = ?" if match_id is not None else ""),
            [match_id] if match_id is not None else [],
        ).fetchall()
        key = name.strip().lower()
        for full, common in rows:
            if key in (full.lower(), common.lower()):
                return str(full)
        # A surname or partial name ("Messi") resolves when exactly one player has every
        # word of it in their full or common name.
        words = key.split()
        hits = {
            str(full): str(common)
            for full, common in rows
            if all(w in f"{full} {common}".lower().split() for w in words)
        }
        if len(hits) == 1:
            return next(iter(hits))
        where = f"match {match_id}" if match_id is not None else "WC 2022"
        if len(hits) > 1:
            options = sorted(hits.values())
            raise ToolError(
                f"Player {name!r} is ambiguous in {where}: {options}. Use the full name."
            )
        candidates = sorted({c for _, c in rows} | {f for f, _ in rows})
        close = (
            difflib.get_close_matches(name, candidates, n=3, cutoff=0.6)
            or sorted(
                {
                    str(common)
                    for _, common in rows
                    if difflib.get_close_matches(key, str(common).lower().split(), n=1, cutoff=0.75)
                }
            )[:3]
        )
        hint = f" Did you mean {close}?" if close else ""
        raise ToolError(f"Player {name!r} is not in {where}.{hint}")

    # --- size caps and provenance ---------------------------------------------------

    def cap_ids(self, ids: list[str]) -> dict[str, Any]:
        """Inline up to MAX_EVENT_IDS; store the full list under a handle if longer."""
        unique = list(dict.fromkeys(ids))
        out: dict[str, Any] = {"event_ids": unique[:MAX_EVENT_IDS], "n_event_ids": len(unique)}
        if len(unique) > MAX_EVENT_IDS:
            handle = "h_" + hashlib.sha1("\n".join(unique).encode()).hexdigest()[:12]
            self.handles[handle] = unique
            out["event_ids_handle"] = handle
            out["note"] = (
                f"{len(unique)} event IDs; first {MAX_EVENT_IDS} shown. Page the rest with "
                f"get_events(handle=...)."
            )
        return out

    def provenance(
        self, tool: str, params: dict[str, Any], ids: list[str] | None = None, **extra: Any
    ) -> dict[str, Any]:
        return {
            "tool": tool,
            "params": {k: v for k, v in params.items() if v is not None},
            **(self.cap_ids(ids) if ids is not None else {}),
            **extra,
            "source": "Data: StatsBomb open data, FIFA World Cup 2022",
        }


def cap_lists(obj: Any, max_items: int = MAX_LIST_ITEMS, path: str = "") -> tuple[Any, list[str]]:
    """Truncate every list inside `obj` to `max_items`; return (capped, truncated paths)."""
    truncated: list[str] = []
    if isinstance(obj, dict):
        out_d = {}
        for k, v in obj.items():
            out_d[k], t = cap_lists(v, max_items, f"{path}.{k}" if path else str(k))
            truncated += t
        return out_d, truncated
    if isinstance(obj, list):
        if len(obj) > max_items:
            truncated.append(f"{path} ({len(obj)} items, first {max_items} shown)")
        items = []
        for i, v in enumerate(obj[:max_items]):
            item, t = cap_lists(v, max_items, f"{path}[{i}]")
            items.append(item)
            truncated += t
        return items, truncated
    return obj, truncated
