"""Spend and rate limits for the public chat (faa.api.limits)."""

from __future__ import annotations

from pathlib import Path

import pytest

from faa.api.limits import DAY_S, HOUR_S, LimitError, Limits, UsageLedger, client_ip


class Clock:
    def __init__(self, t: float = 10 * DAY_S + 3600.0) -> None:  # 01:00 UTC
        self.t = t

    def __call__(self) -> float:
        return self.t


def _ledger(clock: Clock, **kw: float) -> UsageLedger:
    return UsageLedger(None, Limits(**kw), clock)  # type: ignore[arg-type]


def _ask(led: UsageLedger, visitor: str, usd: float | None = 0.002) -> None:
    led.finish(led.start(visitor), usd)


def test_hourly_limit_per_visitor_rolls() -> None:
    clock = Clock()
    led = _ledger(clock, visitor_per_hour=3)
    for _ in range(3):
        _ask(led, "a")
    with pytest.raises(LimitError) as e:
        led.start("a")
    assert e.value.reason == "hourly" and 0 < e.value.retry_after_s <= HOUR_S + 1
    _ask(led, "b")  # another visitor is unaffected
    clock.t += HOUR_S + 1
    _ask(led, "a")  # the window rolled


def test_visitor_daily_spend_resets_at_utc_midnight() -> None:
    clock = Clock()
    led = _ledger(clock, visitor_daily_usd=0.10, visitor_per_hour=100)
    _ask(led, "a", 0.06)
    _ask(led, "a", 0.05)  # 0.06 < 0.10: allowed, overshoots by one question at most
    with pytest.raises(LimitError) as e:
        led.start("a")
    assert e.value.reason == "visitor_daily"
    assert e.value.retry_after_s == pytest.approx(DAY_S - 3600, abs=2)
    clock.t += DAY_S - 3600  # midnight UTC
    _ask(led, "a")


def test_site_daily_cap_applies_to_everyone() -> None:
    led = _ledger(Clock(), site_daily_usd=0.10, visitor_per_hour=100)
    _ask(led, "a", 0.06)
    _ask(led, "b", 0.06)
    with pytest.raises(LimitError) as e:
        led.start("c")
    assert e.value.reason == "site_daily"
    assert led.status(led.visitor("1.2.3.4"))["site_open"] is False


def test_reservation_blocks_parallel_bursts_and_concurrency() -> None:
    led = _ledger(Clock(), visitor_per_hour=2, max_concurrent=3)
    r1, r2 = led.start("a"), led.start("a")  # in flight, not yet settled
    with pytest.raises(LimitError) as e:
        led.start("a")  # a third parallel socket can't slip through
    assert e.value.reason == "hourly"
    led.start("b")
    with pytest.raises(LimitError) as e:
        led.start("c")
    assert e.value.reason == "busy"
    led.finish(r1, None)  # unknown cost keeps the reserved cap
    assert led._spent(0, "a") == pytest.approx(0.10)
    led.finish(r2, 0.001)
    assert led._spent(0, "a") == pytest.approx(0.051)


def test_ledger_survives_restarts_and_hashes_ips(tmp_path: Path) -> None:
    path = tmp_path / "usage.sqlite"
    clock = Clock()
    led = UsageLedger(path, Limits(visitor_per_hour=1), clock)
    v = led.visitor("203.0.113.7")
    assert "203.0.113.7" not in v and len(v) == 16
    _ask(led, v)
    again = UsageLedger(path, Limits(visitor_per_hour=1), clock)
    assert again.visitor("203.0.113.7") == v  # same salt
    with pytest.raises(LimitError):
        again.start(v)
    assert b"203.0.113.7" not in path.read_bytes()


def test_client_ip_trusts_the_header_only_when_configured() -> None:
    h = {"CF-Connecting-IP": "198.51.100.9", "X-Forwarded-For": "198.51.100.9, 10.0.0.1"}
    assert client_ip(h, "10.0.0.1", None) == "10.0.0.1"
    assert client_ip(h, "10.0.0.1", "CF-Connecting-IP") == "198.51.100.9"
    assert client_ip(h, "10.0.0.1", "X-Forwarded-For") == "198.51.100.9"
    assert client_ip({}, None, "CF-Connecting-IP") == "unknown"
