"""Spend and rate limits for the public chat (ADR-032).

Every question is checked before the agent runs and recorded after, in a small SQLite
ledger that survives restarts:

- at most `max_concurrent` questions running at once (the whole site);
- at most `visitor_per_hour` questions per visitor in any rolling hour;
- at most `visitor_daily_usd` measured spend per visitor per UTC day;
- at most `site_daily_usd` measured spend for the whole site per UTC day.

A question is reserved at its budget cap (`per_question_usd`) when it starts, so
parallel sockets can't slip past the limits, and settled at its measured cost when it
ends. Spend checks compare what is already spent with the cap, so the last question of
a day can overshoot it by at most one question's budget. Visitors are identified by a
salted hash of their IP address; the IP itself is never stored.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DAY_S = 86_400
HOUR_S = 3_600


@dataclass(frozen=True)
class Limits:
    per_question_usd: float = 0.05
    visitor_daily_usd: float = 0.50
    visitor_per_hour: int = 10
    site_daily_usd: float = 2.00
    max_concurrent: int = 10


class LimitError(Exception):
    """A limit was hit. `reason` is one of: busy, hourly, visitor_daily, site_daily."""

    def __init__(self, reason: str, message: str, retry_after_s: int) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.retry_after_s = retry_after_s

    def as_event(self) -> dict[str, Any]:
        return {"type": "limit", "reason": self.reason, "message": self.message,
                "retry_after_s": self.retry_after_s}  # fmt: skip


def _minutes(s: int) -> str:
    m = max(1, round(s / 60))
    return f"{m} minute{'s' if m != 1 else ''}" if m < 90 else f"{round(m / 60)} hours"


class UsageLedger:
    """The ledger. `path=None` keeps it in memory (tests, local dev)."""

    def __init__(
        self, path: Path | None, limits: Limits, clock: Callable[[], float] = time.time
    ) -> None:
        self.limits = limits
        self.clock = clock
        self.active = 0  # questions running now (one event loop: no lock needed)
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path) if path else ":memory:", check_same_thread=False)
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, ts REAL NOT NULL,"
            " visitor TEXT NOT NULL, usd REAL NOT NULL);"
            "CREATE INDEX IF NOT EXISTS questions_ts ON questions (ts);"
            "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        )
        row = self.db.execute("SELECT value FROM meta WHERE key = 'salt'").fetchone()
        if row is None:
            row = (secrets.token_hex(16),)
            self.db.execute("INSERT INTO meta VALUES ('salt', ?)", row)
            self.db.commit()
        self._salt = row[0]

    def visitor(self, ip: str) -> str:
        return hashlib.sha256(f"{self._salt}:{ip}".encode()).hexdigest()[:16]

    def _day_start(self, now: float) -> float:
        return now - (now % DAY_S)  # UTC midnight

    def _spent(self, since: float, visitor: str | None = None) -> float:
        sql = "SELECT COALESCE(SUM(usd), 0) FROM questions WHERE ts >= ?"
        args: list[Any] = [since]
        if visitor is not None:
            sql += " AND visitor = ?"
            args.append(visitor)
        return float(self.db.execute(sql, args).fetchone()[0])

    def _hour(self, visitor: str, now: float) -> list[float]:
        rows = self.db.execute(
            "SELECT ts FROM questions WHERE visitor = ? AND ts > ? ORDER BY ts",
            [visitor, now - HOUR_S],
        ).fetchall()
        return [r[0] for r in rows]

    def check(self, visitor: str) -> None:
        """Raise LimitError if this visitor may not ask now."""
        lim, now = self.limits, self.clock()
        to_midnight = int(self._day_start(now) + DAY_S - now) + 1
        if self.active >= lim.max_concurrent:
            raise LimitError("busy", "The analyst is answering other questions right now. "
                         "Please try again in a minute.", 60)  # fmt: skip
        if self._spent(self._day_start(now)) >= lim.site_daily_usd:
            raise LimitError("site_daily", "Today's question budget for the whole site is used "
                         f"up. It resets in {_minutes(to_midnight)} (midnight UTC). The "
                         "reports and replays still work.", to_midnight)  # fmt: skip
        if self._spent(self._day_start(now), visitor) >= lim.visitor_daily_usd:
            raise LimitError("visitor_daily", "You've reached today's question limit. It resets "
                         f"in {_minutes(to_midnight)} (midnight UTC). The reports and "
                         "replays still work.", to_midnight)  # fmt: skip
        hour = self._hour(visitor, now)
        if len(hour) >= lim.visitor_per_hour:
            wait = int(hour[0] + HOUR_S - now) + 1
            raise LimitError("hourly", f"You've asked {lim.visitor_per_hour} questions in the last "
                         f"hour. You can ask again in {_minutes(wait)}.", wait)  # fmt: skip

    def start(self, visitor: str) -> int:
        """Check, then reserve a question at its budget cap. Returns the reservation."""
        self.check(visitor)
        cur = self.db.execute(
            "INSERT INTO questions (ts, visitor, usd) VALUES (?, ?, ?)",
            [self.clock(), visitor, self.limits.per_question_usd],
        )
        self.db.commit()
        self.active += 1
        return int(cur.lastrowid or 0)

    def finish(self, reservation: int, usd: float | None) -> None:
        """Settle at the measured cost (None: unknown, keep the reserved cap)."""
        self.active = max(0, self.active - 1)
        if usd is not None:
            self.db.execute("UPDATE questions SET usd = ? WHERE id = ?",
                            [max(0.0, usd), reservation])  # fmt: skip
        self.db.execute("DELETE FROM questions WHERE ts < ?", [self.clock() - 2 * DAY_S])
        self.db.commit()

    def status(self, visitor: str) -> dict[str, Any]:
        lim, now = self.limits, self.clock()
        day = self._day_start(now)
        used = len(self._hour(visitor, now))
        return {
            "questions_left_this_hour": max(0, lim.visitor_per_hour - used),
            "visitor_budget_left": self._spent(day, visitor) < lim.visitor_daily_usd,
            "site_open": self._spent(day) < lim.site_daily_usd,
            "per_hour": lim.visitor_per_hour,
        }


def client_ip(headers: Any, peer: str | None, header: str | None) -> str:
    """The visitor's IP: from `header` (set by a proxy we trust, e.g. Cloudflare's
    CF-Connecting-IP) when configured, else the socket's peer address."""
    if header:
        value = headers.get(header)
        if value:
            return str(value).split(",")[0].strip()
    return peer or "unknown"
