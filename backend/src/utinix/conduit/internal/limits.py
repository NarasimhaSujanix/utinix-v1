"""Limits from Policy (``gateway.limits``), cached briefly and denied on any doubt.

Two kinds, both per minute: tokens (per user and per department) and questions (per user,
POL-GW-01: 30 a minute by default).

A failed, slow or malformed lookup raises ``PolicyUnavailable``. Failures are never cached and
an expired entry is never served, so a broken policy store denies requests instead of running
them on stale or default limits.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial

from utinix.conduit.errors import PolicyUnavailable
from utinix.conduit.internal.token_bucket import BucketSpec
from utinix.conduit.ports import Clock, GatewayPolicyPort

LIMITS_KEY = "gateway.limits"
UNASSIGNED = "unassigned"
POLICY_FAILED_EVENT = "conduit.policy_failed"
# Far above any real budget; keeps bucket arithmetic in float range.
MAX_LIMIT = 10**12

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class GatewayLimits:
    user: BucketSpec
    department: BucketSpec
    # Questions per user: one per answer call (``GatewayConfig.request_counted_aliases``).
    user_requests: BucketSpec


def _positive_int(raw: Mapping[str, object], key: str) -> int:
    if key not in raw:
        raise ValueError(f"{LIMITS_KEY} is missing {key}")
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{LIMITS_KEY}.{key} must be an integer")
    if value <= 0:
        raise ValueError(f"{LIMITS_KEY}.{key} must be positive")
    if value > MAX_LIMIT:
        raise ValueError(f"{LIMITS_KEY}.{key} must be at most {MAX_LIMIT}")
    return value


def parse_limits(raw: Mapping[str, object]) -> GatewayLimits:
    """Validate a ``gateway.limits`` policy value. Raises ``ValueError`` on any defect."""
    return GatewayLimits(
        user=BucketSpec(
            capacity=_positive_int(raw, "user_burst_tokens"),
            refill_per_s=_positive_int(raw, "user_tokens_per_minute") / 60,
        ),
        department=BucketSpec(
            capacity=_positive_int(raw, "department_burst_tokens"),
            refill_per_s=_positive_int(raw, "department_tokens_per_minute") / 60,
        ),
        user_requests=_per_minute(_positive_int(raw, "user_requests_per_minute")),
    )


def _per_minute(count: int) -> BucketSpec:
    """``count`` a minute, and at most a minute's worth at once."""
    return BucketSpec(capacity=count, refill_per_s=count / 60)


def department_scope(department: str | None) -> str:
    """Policy scope for a department. Callers without one share the ``unassigned`` scope."""
    name = department.strip() if department else ""
    return f"department:{name or UNASSIGNED}"


class LimitsCache:
    """Per-scope cache of parsed limits. Concurrent misses share one bounded lookup."""

    def __init__(
        self, policy: GatewayPolicyPort, clock: Clock, *, ttl_s: float, timeout_s: float = 2.0
    ) -> None:
        if ttl_s <= 0:
            raise ValueError("ttl_s must be positive")
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self._policy = policy
        self._clock = clock
        self._ttl_s = ttl_s
        self._timeout_s = timeout_s
        self._entries: dict[str, tuple[float, GatewayLimits]] = {}
        self._inflight: dict[str, asyncio.Task[GatewayLimits]] = {}

    def _fresh(self, scope: str) -> GatewayLimits | None:
        entry = self._entries.get(scope)
        if entry is None:
            return None
        expires_at, limits = entry
        if self._clock.monotonic() >= expires_at:
            del self._entries[scope]
            return None
        return limits

    async def get(self, department: str | None) -> GatewayLimits:
        scope = department_scope(department)
        cached = self._fresh(scope)
        if cached is not None:
            return cached
        task = self._inflight.get(scope)
        if task is None:
            task = asyncio.get_running_loop().create_task(self._fetch(scope))
            self._inflight[scope] = task
            task.add_done_callback(partial(self._done, scope))
        try:
            # Shielded: one caller leaving must not cancel the lookup others are waiting on.
            return await asyncio.shield(task)
        except PolicyUnavailable as exc:
            # A fresh error per waiter; re-raising the shared one would grow its traceback.
            raise PolicyUnavailable() from exc.__cause__

    async def _fetch(self, scope: str) -> GatewayLimits:
        try:
            async with asyncio.timeout(self._timeout_s):
                raw = await self._policy.get(LIMITS_KEY, scope)
            limits = parse_limits(raw)
        except Exception as exc:
            _log.exception(POLICY_FAILED_EVENT, extra={"error.type": type(exc).__name__})
            raise PolicyUnavailable() from exc
        self._entries[scope] = (self._clock.monotonic() + self._ttl_s, limits)
        return limits

    def _done(self, scope: str, task: asyncio.Task[GatewayLimits]) -> None:
        if self._inflight.get(scope) is task:
            del self._inflight[scope]
        if not task.cancelled():
            task.exception()  # marks it retrieved even if every waiter left
