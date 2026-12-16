"""Token buckets for per-user and per-department limits.

A request reserves its worst case (prompt estimate + output cap) in every bucket it draws on,
all or nothing, then settles against actual usage when it ends, so unused tokens go back.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from utinix.conduit.ports import Clock


@dataclass(frozen=True, slots=True)
class BucketSpec:
    """A bucket holds at most ``capacity`` tokens and refills at ``refill_per_s``."""

    capacity: int
    refill_per_s: float

    def __post_init__(self) -> None:
        if self.capacity <= 0 or self.refill_per_s <= 0:
            raise ValueError("bucket capacity and refill rate must be positive")


class Reservation:
    """Tokens taken from every bucket in ``keys``; settle exactly once."""

    __slots__ = ("_settled", "keys", "specs", "tokens")

    def __init__(self, keys: tuple[str, ...], specs: tuple[BucketSpec, ...], tokens: int) -> None:
        self.keys = keys
        self.specs = specs  # kept so a bucket evicted meanwhile can be recreated on settle
        self.tokens = tokens
        self._settled = False

    @property
    def settled(self) -> bool:
        return self._settled

    def claim_settlement(self) -> bool:
        """True the first time only."""
        if self._settled:
            return False
        self._settled = True
        return True


@dataclass(frozen=True, slots=True)
class Denied:
    """Not enough tokens. ``never``: the request exceeds a bucket's capacity; retry can't help."""

    retry_after_s: float
    never: bool


class _Bucket:
    __slots__ = ("level", "spec", "updated")

    def __init__(self, spec: BucketSpec, now: float) -> None:
        self.spec = spec
        self.level = float(spec.capacity)
        self.updated = now

    def refill(self, now: float) -> None:
        if now > self.updated:
            elapsed = now - self.updated
            self.level = min(
                float(self.spec.capacity), self.level + elapsed * self.spec.refill_per_s
            )
            self.updated = now


class TokenBuckets:
    """Lazily refilled buckets keyed by string (e.g. ``user:<hmac>``, ``dept:<name>``).

    Every method is synchronous and contains no ``await``, so a check-and-debit is atomic on one
    event loop without a lock. Memory is bounded: past ``max_keys`` buckets, full ones are
    evicted, which loses nothing because a full bucket behaves exactly like a new one.
    """

    def __init__(self, clock: Clock, *, max_keys: int = 100_000) -> None:
        if max_keys <= 0:
            raise ValueError("max_keys must be positive")
        self._clock = clock
        self._max_keys = max_keys
        self._sweep_every = max(1, max_keys // 10)
        self._inserts_since_sweep = 0
        self._buckets: dict[str, _Bucket] = {}

    def __len__(self) -> int:
        return len(self._buckets)

    def try_reserve(
        self, demands: Sequence[tuple[str, BucketSpec]], tokens: int
    ) -> Reservation | Denied:
        if tokens <= 0:
            raise ValueError("tokens must be positive")
        if not demands:
            raise ValueError("at least one bucket is required")
        keys = tuple(key for key, _ in demands)
        if len(set(keys)) != len(keys):
            raise ValueError("bucket keys must be distinct")

        now = self._clock.monotonic()
        buckets = [self._bucket(key, spec, now) for key, spec in demands]
        result: Reservation | Denied
        if any(tokens > b.spec.capacity for b in buckets):
            result = Denied(retry_after_s=0.0, never=True)
        else:
            waits = [(tokens - b.level) / b.spec.refill_per_s for b in buckets if b.level < tokens]
            if waits:
                result = Denied(retry_after_s=max(waits), never=False)
            else:
                for b in buckets:
                    b.level -= tokens
                result = Reservation(keys, tuple(b.spec for b in buckets), tokens)
        self._maybe_sweep(now)
        return result

    def settle(self, reservation: Reservation, used: int) -> None:
        """Refund ``reserved - used``; debit any overuse, at most down to ``-capacity``."""
        if used < 0:
            raise ValueError("used must not be negative")
        if not reservation.claim_settlement():
            return
        delta = reservation.tokens - used
        if delta == 0:
            return
        now = self._clock.monotonic()
        for key, spec in zip(reservation.keys, reservation.specs, strict=True):
            b = self._buckets.get(key)
            if b is None:
                b = self._insert(key, spec, now)
            else:
                b.refill(now)
            cap = float(b.spec.capacity)
            b.level = min(cap, b.level + delta) if delta > 0 else max(-cap, b.level + delta)
        self._maybe_sweep(now)

    def level(self, key: str) -> float | None:
        b = self._buckets.get(key)
        if b is None:
            return None
        b.refill(self._clock.monotonic())
        return b.level

    def _bucket(self, key: str, spec: BucketSpec, now: float) -> _Bucket:
        b = self._buckets.get(key)
        if b is None:
            return self._insert(key, spec, now)
        b.refill(now)
        if b.spec != spec:
            b.spec = spec
            b.level = min(b.level, float(spec.capacity))
        return b

    def _insert(self, key: str, spec: BucketSpec, now: float) -> _Bucket:
        b = _Bucket(spec, now)
        self._buckets[key] = b
        self._inserts_since_sweep += 1
        return b

    def _maybe_sweep(self, now: float) -> None:
        # Runs after the debit, so a bucket a live reservation just drew on is never full here.
        if len(self._buckets) <= self._max_keys or self._inserts_since_sweep < self._sweep_every:
            return
        self._inserts_since_sweep = 0
        full: list[str] = []
        for key, b in self._buckets.items():
            b.refill(now)
            if b.level >= b.spec.capacity:
                full.append(key)
        for key in full:
            del self._buckets[key]
