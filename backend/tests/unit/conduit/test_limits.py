from __future__ import annotations

import asyncio
from collections.abc import Mapping

import pytest

from utinix.conduit.errors import PolicyUnavailable
from utinix.conduit.fakes import FakeClock, FakePolicy
from utinix.conduit.internal.limits import (
    LIMITS_KEY,
    MAX_LIMIT,
    GatewayLimits,
    LimitsCache,
    department_scope,
    parse_limits,
)
from utinix.conduit.internal.token_bucket import BucketSpec

VALID: dict[str, object] = {
    "user_tokens_per_minute": 6_000,
    "user_burst_tokens": 12_000,
    "department_tokens_per_minute": 60_000,
    "department_burst_tokens": 120_000,
    "user_requests_per_minute": 30,
}


def test_parse_valid_limits() -> None:
    limits = parse_limits({**VALID, "unrelated": "ignored"})
    assert limits == GatewayLimits(
        user=BucketSpec(capacity=12_000, refill_per_s=100.0),
        department=BucketSpec(capacity=120_000, refill_per_s=1_000.0),
        # POL-GW-01: 30 questions a minute, at most a minute's worth at once.
        user_requests=BucketSpec(capacity=30, refill_per_s=0.5),
    )


@pytest.mark.parametrize("key", sorted(VALID))
@pytest.mark.parametrize("bad", [None, True, "6000", 0, -1, 6000.0])
def test_parse_rejects_each_invalid_form(key: str, bad: object) -> None:
    raw: dict[str, object] = dict(VALID)
    if bad is None:
        del raw[key]
    else:
        raw[key] = bad
    with pytest.raises(ValueError, match=key):
        parse_limits(raw)


@pytest.mark.parametrize(
    ("department", "scope"),
    [
        ("commercial", "department:commercial"),
        (" hr ", "department:hr"),
        (None, "department:unassigned"),
        ("", "department:unassigned"),
        ("   ", "department:unassigned"),
    ],
)
def test_department_scope(department: str | None, scope: str) -> None:
    assert department_scope(department) == scope


def test_ttl_must_be_positive() -> None:
    with pytest.raises(ValueError, match="ttl_s"):
        LimitsCache(FakePolicy(), FakeClock(), ttl_s=0)


async def test_cache_hit_within_ttl_then_refetch_after() -> None:
    policy, clock = FakePolicy(limits=VALID), FakeClock()
    cache = LimitsCache(policy, clock, ttl_s=30)
    first = await cache.get("hr")
    clock.advance(29.9)
    assert await cache.get("hr") is first
    assert policy.calls == [(LIMITS_KEY, "department:hr")]
    clock.advance(0.1)
    await cache.get("hr")
    assert len(policy.calls) == 2


async def test_scopes_are_cached_separately() -> None:
    policy = FakePolicy(limits=VALID)
    policy.overrides["department:hr"] = {**VALID, "user_burst_tokens": 1}
    cache = LimitsCache(policy, FakeClock(), ttl_s=30)
    assert (await cache.get("hr")).user.capacity == 1
    assert (await cache.get("commercial")).user.capacity == 12_000
    assert (await cache.get(None)).user.capacity == 12_000
    assert [scope for _, scope in policy.calls] == [
        "department:hr",
        "department:commercial",
        "department:unassigned",
    ]


async def test_broken_policy_denies_and_is_not_cached() -> None:
    policy = FakePolicy(limits=VALID, broken=True)
    cache = LimitsCache(policy, FakeClock(), ttl_s=30)
    with pytest.raises(PolicyUnavailable) as info:
        await cache.get("hr")
    assert isinstance(info.value.__cause__, ConnectionError)
    policy.broken = False
    await cache.get("hr")
    assert len(policy.calls) == 2


async def test_malformed_policy_denies() -> None:
    cache = LimitsCache(FakePolicy(limits={**VALID, "user_burst_tokens": 0}), FakeClock(), ttl_s=30)
    with pytest.raises(PolicyUnavailable) as info:
        await cache.get("hr")
    assert isinstance(info.value.__cause__, ValueError)


async def test_expired_entry_is_never_served_when_policy_breaks() -> None:
    policy, clock = FakePolicy(limits=VALID), FakeClock()
    cache = LimitsCache(policy, clock, ttl_s=30)
    await cache.get("hr")
    policy.broken = True
    clock.advance(30)
    with pytest.raises(PolicyUnavailable):
        await cache.get("hr")


class _GatedPolicy:
    """Blocks every lookup until released, so concurrent misses overlap."""

    def __init__(self) -> None:
        self.calls = 0
        self.release = asyncio.Event()

    async def get(self, key: str, scope: str) -> Mapping[str, object]:
        del key, scope
        self.calls += 1
        await self.release.wait()
        return VALID


async def test_concurrent_misses_make_one_policy_call() -> None:
    policy = _GatedPolicy()
    cache = LimitsCache(policy, FakeClock(), ttl_s=30)
    tasks = [asyncio.create_task(cache.get("hr")) for _ in range(20)]
    await asyncio.sleep(0)
    policy.release.set()
    results = await asyncio.gather(*tasks)
    assert policy.calls == 1
    assert all(r is results[0] for r in results)


async def test_a_caller_leaving_does_not_cancel_the_shared_lookup() -> None:
    policy = _GatedPolicy()
    cache = LimitsCache(policy, FakeClock(), ttl_s=30)
    first = asyncio.create_task(cache.get("hr"))
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.create_task(cache.get("hr"))
    await asyncio.sleep(0)
    policy.release.set()
    assert (await second).user.capacity == 12_000
    assert policy.calls == 1


async def test_a_hung_policy_store_is_denied_after_the_timeout() -> None:
    policy = FakePolicy(hang=True)
    cache = LimitsCache(policy, FakeClock(), ttl_s=30, timeout_s=0.01)

    with pytest.raises(PolicyUnavailable) as info:
        await cache.get("hr")

    assert isinstance(info.value.__cause__, TimeoutError)


async def test_concurrent_waiters_share_one_failed_lookup_and_each_get_their_own_error() -> None:
    policy = FakePolicy(broken=True)
    cache = LimitsCache(policy, FakeClock(), ttl_s=30)

    results = await asyncio.gather(*(cache.get("hr") for _ in range(10)), return_exceptions=True)

    assert len(policy.calls) == 1
    assert all(isinstance(r, PolicyUnavailable) for r in results)
    assert len({id(r) for r in results}) == 10
    assert all(
        isinstance(r.__cause__, ConnectionError) for r in results if isinstance(r, Exception)
    )


@pytest.mark.parametrize("value", [MAX_LIMIT + 1, 10**400])
def test_absurdly_large_limits_are_rejected(value: int) -> None:
    with pytest.raises(ValueError, match="at most"):
        parse_limits({**VALID, "user_burst_tokens": value})


def test_timeout_must_be_positive() -> None:
    with pytest.raises(ValueError, match="timeout_s"):
        LimitsCache(FakePolicy(), FakeClock(), ttl_s=30, timeout_s=0)
