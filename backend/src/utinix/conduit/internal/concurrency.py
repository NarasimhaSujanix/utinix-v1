"""The global cap on concurrent generations.

Excess requests are shed at once (429 + retry_after_s), never queued: a queue in front of the
model server only moves the overload into memory.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

from collections.abc import Callable


class Permit:
    """One slot under the cap. ``release`` is idempotent."""

    __slots__ = ("_on_release", "_released")

    def __init__(self, on_release: Callable[[], None]) -> None:
        self._on_release = on_release
        self._released = False

    @property
    def released(self) -> bool:
        return self._released

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._on_release()


class ConcurrencyLimiter:
    """A non-blocking counting limiter.

    Not ``asyncio.Semaphore``: its ``release`` silently raises the count past the limit when
    called twice. Here each permit releases at most once, so ``0 <= in_use <= limit`` always.
    """

    def __init__(self, limit: int) -> None:
        if limit <= 0:
            raise ValueError("limit must be positive")
        self._limit = limit
        self._in_use = 0

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def in_use(self) -> int:
        return self._in_use

    def try_acquire(self) -> Permit | None:
        """A permit, or ``None`` at the cap. Never waits."""
        if self._in_use >= self._limit:
            return None
        self._in_use += 1
        return Permit(self._release_one)

    def _release_one(self) -> None:
        self._in_use -= 1
