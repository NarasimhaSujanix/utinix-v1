"""Token buckets: reserve all-or-nothing, settle once, bounded debt and memory."""

from __future__ import annotations

import random

import pytest

from utinix.conduit.fakes import FakeClock
from utinix.conduit.internal.token_bucket import BucketSpec, Denied, Reservation, TokenBuckets

USER = BucketSpec(capacity=1_000, refill_per_s=10.0)
DEPT = BucketSpec(capacity=5_000, refill_per_s=50.0)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def buckets(clock: FakeClock) -> TokenBuckets:
    return TokenBuckets(clock)


def reserve(buckets: TokenBuckets, tokens: int, *keys: tuple[str, BucketSpec]) -> Reservation:
    result = buckets.try_reserve(list(keys) or [("u", USER)], tokens)
    assert isinstance(result, Reservation)
    return result


def test_new_bucket_starts_full_and_debits(buckets: TokenBuckets) -> None:
    assert buckets.level("u") is None
    r = reserve(buckets, 300)
    assert r.keys == ("u",)
    assert r.tokens == 300
    assert buckets.level("u") == 700


def test_deny_reports_exact_wait(buckets: TokenBuckets) -> None:
    reserve(buckets, 900)
    denied = buckets.try_reserve([("u", USER)], 300)
    assert denied == Denied(retry_after_s=20.0, never=False)  # short 200 at 10/s
    assert buckets.level("u") == 100


def test_all_or_nothing_across_buckets(buckets: TokenBuckets) -> None:
    small_dept = BucketSpec(capacity=1_000, refill_per_s=1.0)
    reserve(buckets, 900, ("other", USER), ("d", small_dept))
    denied = buckets.try_reserve([("u", USER), ("d", small_dept)], 500)
    assert isinstance(denied, Denied)
    assert not denied.never
    assert denied.retry_after_s == 400.0
    assert buckets.level("u") == 1_000  # the user bucket was not debited
    assert buckets.level("d") == 100


def test_retry_after_is_the_slowest_short_bucket(buckets: TokenBuckets) -> None:
    reserve(buckets, 1_000, ("u", USER), ("d", DEPT))
    denied = buckets.try_reserve([("u", USER), ("d", DEPT)], 100)
    assert denied == Denied(retry_after_s=10.0, never=False)  # user: 100/10; dept has 4000


def test_request_above_capacity_is_never(buckets: TokenBuckets) -> None:
    denied = buckets.try_reserve([("u", USER), ("d", DEPT)], 1_001)
    assert denied == Denied(retry_after_s=0.0, never=True)
    assert buckets.level("u") == 1_000


def test_refill_over_time_is_capped(buckets: TokenBuckets, clock: FakeClock) -> None:
    reserve(buckets, 1_000)
    clock.advance(30)
    assert buckets.level("u") == 300
    clock.advance(10_000)
    assert buckets.level("u") == 1_000


def test_clock_going_backwards_adds_nothing(buckets: TokenBuckets, clock: FakeClock) -> None:
    reserve(buckets, 1_000)
    clock.mono -= 500
    assert buckets.level("u") == 0
    clock.mono += 500
    assert buckets.level("u") == 0  # returning to the last seen time adds nothing
    clock.advance(1)
    assert buckets.level("u") == 10


def test_settle_refunds_unused(buckets: TokenBuckets) -> None:
    r = reserve(buckets, 800, ("u", USER), ("d", DEPT))
    buckets.settle(r, 300)
    assert buckets.level("u") == 700  # 200 left + 500 unused back
    assert buckets.level("d") == 4_700
    assert r.settled


def test_settle_refund_is_capped(buckets: TokenBuckets, clock: FakeClock) -> None:
    r = reserve(buckets, 800)
    clock.advance(1_000)
    buckets.settle(r, 0)
    assert buckets.level("u") == 1_000


def test_settle_overuse_debits_with_floor(buckets: TokenBuckets) -> None:
    r = reserve(buckets, 500)
    buckets.settle(r, 700)
    assert buckets.level("u") == 300
    r2 = reserve(buckets, 300)
    buckets.settle(r2, 100_000)
    assert buckets.level("u") == -1_000


def test_settle_twice_is_noop(buckets: TokenBuckets) -> None:
    r = reserve(buckets, 500)
    buckets.settle(r, 100)
    buckets.settle(r, 0)
    assert buckets.level("u") == 900  # the first settle's 400 refund only


def test_settle_exact_usage_changes_nothing(buckets: TokenBuckets) -> None:
    r = reserve(buckets, 500)
    buckets.settle(r, 500)
    assert buckets.level("u") == 500


def test_spec_shrink_clamps_level(buckets: TokenBuckets) -> None:
    reserve(buckets, 100)
    smaller = BucketSpec(capacity=400, refill_per_s=10.0)
    r = reserve(buckets, 100, ("u", smaller))
    assert buckets.level("u") == 300
    buckets.settle(r, 0)
    assert buckets.level("u") == 400


def test_spec_growth_keeps_level(buckets: TokenBuckets) -> None:
    reserve(buckets, 600)
    bigger = BucketSpec(capacity=2_000, refill_per_s=10.0)
    reserve(buckets, 100, ("u", bigger))
    assert buckets.level("u") == 300


def test_eviction_is_lossless_and_skips_non_full(clock: FakeClock) -> None:
    buckets = TokenBuckets(clock, max_keys=10)
    busy = reserve(buckets, 1_000, ("busy", USER))
    for i in range(10):
        r = reserve(buckets, 10, (f"k{i}", USER))
        buckets.settle(r, 0)  # back to full
    # The sweep on k9's insert evicted k0..k8 (full); k9 was mid-reservation, busy is in debt.
    assert len(buckets) == 2
    assert buckets.level("busy") == 0
    buckets.settle(busy, 0)
    assert buckets.level("busy") == 1_000


def test_settle_after_eviction_recreates_full(clock: FakeClock) -> None:
    buckets = TokenBuckets(clock, max_keys=1)
    r = reserve(buckets, 500)
    clock.advance(100)  # refilled to full: evictable
    reserve(buckets, 1, ("x", USER))
    reserve(buckets, 1, ("y", USER))
    assert buckets.level("u") is None
    buckets.settle(r, 700)  # 200 overuse applies to a fresh, full bucket
    assert buckets.level("u") == 800


def test_sweep_is_amortized(clock: FakeClock) -> None:
    buckets = TokenBuckets(clock, max_keys=100)
    for i in range(101):
        reserve(buckets, 1, (f"k{i}", USER))
    clock.advance(1)
    assert len(buckets) == 101  # a sweep ran at the 101st key, but nothing was full then
    for i in range(101, 105):
        buckets.try_reserve([(f"k{i}", USER)], 1)
    assert len(buckets) == 105  # fewer than max_keys // 10 inserts since the last sweep
    for i in range(105, 112):
        buckets.try_reserve([(f"k{i}", USER)], 1)
    assert len(buckets) < 105


@pytest.mark.parametrize(
    ("demands", "tokens", "match"),
    [
        ([("u", USER)], 0, "tokens"),
        ([("u", USER)], -5, "tokens"),
        ([], 10, "at least one"),
        ([("u", USER), ("u", DEPT)], 10, "distinct"),
    ],
)
def test_reserve_validation(
    buckets: TokenBuckets, demands: list[tuple[str, BucketSpec]], tokens: int, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        buckets.try_reserve(demands, tokens)


def test_settle_rejects_negative_usage(buckets: TokenBuckets) -> None:
    r = reserve(buckets, 10)
    with pytest.raises(ValueError, match="negative"):
        buckets.settle(r, -1)
    assert not r.settled


@pytest.mark.parametrize(("capacity", "rate"), [(0, 1.0), (-1, 1.0), (10, 0.0), (10, -1.0)])
def test_spec_validation(capacity: int, rate: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        BucketSpec(capacity=capacity, refill_per_s=rate)


def test_max_keys_validation(clock: FakeClock) -> None:
    with pytest.raises(ValueError, match="max_keys"):
        TokenBuckets(clock, max_keys=0)


def test_random_operations_keep_levels_in_bounds(clock: FakeClock) -> None:
    rng = random.Random(7)  # noqa: S311 - deterministic test data, not security
    buckets = TokenBuckets(clock, max_keys=8)
    specs = {
        f"k{i}": BucketSpec(capacity=rng.randint(50, 500), refill_per_s=5.0) for i in range(12)
    }
    open_reservations: list[Reservation] = []
    for _ in range(5_000):
        op = rng.random()
        if op < 0.5:
            keys = rng.sample(sorted(specs), rng.randint(1, 3))
            result = buckets.try_reserve([(k, specs[k]) for k in keys], rng.randint(1, 600))
            if isinstance(result, Reservation):
                open_reservations.append(result)
        elif op < 0.8 and open_reservations:
            r = open_reservations.pop(rng.randrange(len(open_reservations)))
            buckets.settle(r, rng.randint(0, r.tokens * 3))
        elif op < 0.95:
            clock.advance(rng.random() * 20)
        else:
            clock.mono -= rng.random() * 5
        for key, spec in specs.items():
            level = buckets.level(key)
            if level is not None:
                assert -spec.capacity <= level <= spec.capacity
