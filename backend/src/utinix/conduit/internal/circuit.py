"""A per-alias circuit breaker: stop sending work to a model server that keeps failing.

Closed: consecutive failures are counted and a success resets them. At the threshold the circuit
opens and calls are denied until the cooldown ends. Then it is half-open: one trial call goes
through; its success closes the circuit, its failure opens it again. A trial that never reports
(its caller vanished) is replaced after another cooldown, so the circuit cannot wedge half-open.

Reports that arrive while open come from calls started before the trip; they carry stale news and
are ignored. In half-open a report cannot be told apart from the trial's, and is taken as it.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from utinix.conduit.ports import Clock

CircuitState = Literal["closed", "open", "half_open"]


@dataclass(slots=True)
class _Circuit:
    failures: int = 0
    opened_at: float | None = None
    trial_started: float | None = None


class CircuitBreaker:
    def __init__(self, clock: Clock, *, failure_threshold: int, cooldown_s: float) -> None:
        if failure_threshold <= 0:
            raise ValueError("failure_threshold must be positive")
        if cooldown_s <= 0:
            raise ValueError("cooldown_s must be positive")
        self._clock = clock
        self._threshold = failure_threshold
        self._cooldown = cooldown_s
        self._circuits: dict[str, _Circuit] = {}

    def state(self, key: str) -> CircuitState:
        return self._state(self._circuits.get(key), self._clock.monotonic())

    def before_call(self, key: str) -> float | None:
        """``None`` to go ahead, or the seconds to wait before trying again."""
        c = self._circuits.get(key)
        now = self._clock.monotonic()
        if c is None or c.opened_at is None:
            return None
        if self._state(c, now) == "open":
            return min(self._cooldown, c.opened_at + self._cooldown - now)
        abandoned = c.trial_started is not None and now - c.trial_started > self._cooldown
        if c.trial_started is None or abandoned:
            c.trial_started = now
            return None
        return self._cooldown

    def on_success(self, key: str) -> None:
        c = self._circuits.get(key)
        if c is None or self._state(c, self._clock.monotonic()) == "open":
            return
        del self._circuits[key]

    def release_trial(self, key: str) -> None:
        """A call that ended without news (cancelled, unexpected error) frees the trial slot now,
        instead of blocking the alias until the trial is deemed abandoned."""
        c = self._circuits.get(key)
        if c is not None and self._state(c, self._clock.monotonic()) == "half_open":
            c.trial_started = None

    def on_failure(self, key: str) -> None:
        now = self._clock.monotonic()
        c = self._circuits.setdefault(key, _Circuit())
        state = self._state(c, now)
        if state == "open":
            return
        if state == "half_open":
            c.opened_at = now
            c.trial_started = None
            return
        c.failures += 1
        if c.failures >= self._threshold:
            c.opened_at = now
            c.trial_started = None

    def _state(self, c: _Circuit | None, now: float) -> CircuitState:
        if c is None or c.opened_at is None:
            return "closed"
        if now < c.opened_at + self._cooldown:
            return "open"
        return "half_open"
