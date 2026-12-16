"""The 32-generation cap: shed, never queue; a permit releases once."""

from __future__ import annotations

import asyncio

import pytest

from utinix.conduit.internal.concurrency import ConcurrencyLimiter, Permit


def test_cap_then_none() -> None:
    limiter = ConcurrencyLimiter(32)
    permits = [limiter.try_acquire() for _ in range(32)]
    assert all(p is not None for p in permits)
    assert limiter.in_use == 32
    assert limiter.try_acquire() is None
    assert limiter.in_use == 32


def test_release_frees_one_slot() -> None:
    limiter = ConcurrencyLimiter(2)
    first = limiter.try_acquire()
    assert first is not None
    assert limiter.try_acquire() is not None
    assert limiter.try_acquire() is None
    first.release()
    assert first.released
    assert limiter.in_use == 1
    assert limiter.try_acquire() is not None
    assert limiter.try_acquire() is None


def test_double_release_frees_only_one() -> None:
    limiter = ConcurrencyLimiter(2)
    a = limiter.try_acquire()
    b = limiter.try_acquire()
    assert a is not None
    assert b is not None
    a.release()
    a.release()
    assert limiter.in_use == 1
    b.release()
    b.release()
    assert limiter.in_use == 0
    assert limiter.limit == 2


@pytest.mark.parametrize("limit", [0, -1])
def test_limit_validation(limit: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        ConcurrencyLimiter(limit)


async def test_48_concurrent_requests_admit_exactly_32() -> None:
    limiter = ConcurrencyLimiter(32)
    gate = asyncio.Event()
    all_arrived = asyncio.Event()
    arrived = 0
    peak = 0

    async def request() -> bool:
        nonlocal arrived, peak
        permit: Permit | None = limiter.try_acquire()
        peak = max(peak, limiter.in_use)
        arrived += 1
        if arrived == 48:
            all_arrived.set()
        if permit is None:
            return False
        try:
            await gate.wait()
        finally:
            permit.release()
        return True

    tasks = [asyncio.create_task(request()) for _ in range(48)]
    await all_arrived.wait()
    assert limiter.in_use == 32
    gate.set()
    results = await asyncio.gather(*tasks)
    assert results.count(True) == 32
    assert results.count(False) == 16
    assert peak == 32
    assert limiter.in_use == 0


async def test_cancelled_holder_releases_its_slot() -> None:
    limiter = ConcurrencyLimiter(1)
    started = asyncio.Event()

    async def holder() -> None:
        permit = limiter.try_acquire()
        assert permit is not None
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            permit.release()

    task = asyncio.create_task(holder())
    await started.wait()
    assert limiter.try_acquire() is None
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert limiter.in_use == 0
