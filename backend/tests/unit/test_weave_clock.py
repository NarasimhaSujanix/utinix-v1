"""Unit tests for Weave's Clock port and its two implementations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from utinix.weave.fakes import FakeClock
from utinix.weave.internal.clock import SystemClock


def test_system_clock_returns_utc_aware() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


def test_fake_clock_starts_at_configured_time() -> None:
    start = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    clock = FakeClock(start=start)
    assert clock.now() == start


def test_fake_clock_advance() -> None:
    start = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    clock = FakeClock(start=start)
    clock.advance(timedelta(seconds=30))
    assert clock.now() == datetime(2026, 12, 15, 10, 0, 30, tzinfo=UTC)
