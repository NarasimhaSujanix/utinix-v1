"""Per-alias circuit breaker: closed, open, half-open with a single trial."""

from __future__ import annotations

import pytest

from utinix.conduit.fakes import FakeClock
from utinix.conduit.internal.circuit import CircuitBreaker


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def breaker(clock: FakeClock) -> CircuitBreaker:
    return CircuitBreaker(clock, failure_threshold=3, cooldown_s=30.0)


def trip(breaker: CircuitBreaker, key: str = "reason") -> None:
    for _ in range(3):
        assert breaker.before_call(key) is None
        breaker.on_failure(key)


def test_closed_by_default(breaker: CircuitBreaker) -> None:
    assert breaker.state("reason") == "closed"
    assert breaker.before_call("reason") is None


def test_opens_at_threshold(breaker: CircuitBreaker) -> None:
    breaker.on_failure("reason")
    breaker.on_failure("reason")
    assert breaker.state("reason") == "closed"
    breaker.on_failure("reason")
    assert breaker.state("reason") == "open"
    assert breaker.before_call("reason") == 30.0


def test_success_resets_consecutive_failures(breaker: CircuitBreaker) -> None:
    breaker.on_failure("reason")
    breaker.on_failure("reason")
    breaker.on_success("reason")
    breaker.on_failure("reason")
    breaker.on_failure("reason")
    assert breaker.state("reason") == "closed"


def test_open_reports_remaining_cooldown(breaker: CircuitBreaker, clock: FakeClock) -> None:
    trip(breaker)
    clock.advance(12)
    assert breaker.before_call("reason") == 18.0


def test_half_open_admits_one_trial(breaker: CircuitBreaker, clock: FakeClock) -> None:
    trip(breaker)
    clock.advance(30)
    assert breaker.state("reason") == "half_open"
    assert breaker.before_call("reason") is None
    assert breaker.before_call("reason") == 30.0
    assert breaker.before_call("reason") == 30.0


def test_trial_success_closes(breaker: CircuitBreaker, clock: FakeClock) -> None:
    trip(breaker)
    clock.advance(30)
    assert breaker.before_call("reason") is None
    breaker.on_success("reason")
    assert breaker.state("reason") == "closed"
    breaker.on_failure("reason")
    breaker.on_failure("reason")
    assert breaker.state("reason") == "closed"  # the failure count restarted at zero


def test_released_trial_frees_the_slot_at_once(breaker: CircuitBreaker, clock: FakeClock) -> None:
    trip(breaker)
    clock.advance(30)
    assert breaker.before_call("reason") is None
    breaker.release_trial("reason")
    assert breaker.state("reason") == "half_open"
    assert breaker.before_call("reason") is None


def test_release_trial_outside_half_open_changes_nothing(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    breaker.release_trial("reason")
    assert breaker.state("reason") == "closed"
    trip(breaker)
    breaker.release_trial("reason")
    assert breaker.before_call("reason") == 30.0


def test_trial_failure_reopens(breaker: CircuitBreaker, clock: FakeClock) -> None:
    trip(breaker)
    clock.advance(30)
    assert breaker.before_call("reason") is None
    clock.advance(5)
    breaker.on_failure("reason")
    assert breaker.state("reason") == "open"
    assert breaker.before_call("reason") == 30.0
    clock.advance(30)
    assert breaker.before_call("reason") is None


def test_abandoned_trial_is_replaced(breaker: CircuitBreaker, clock: FakeClock) -> None:
    trip(breaker)
    clock.advance(30)
    assert breaker.before_call("reason") is None  # trial that never reports
    clock.advance(30)
    assert breaker.before_call("reason") == 30.0  # exactly cooldown: not yet abandoned
    clock.advance(0.5)
    assert breaker.before_call("reason") is None  # new trial
    assert breaker.before_call("reason") == 30.0


def test_stragglers_while_open_are_ignored(breaker: CircuitBreaker, clock: FakeClock) -> None:
    trip(breaker)
    clock.advance(10)
    breaker.on_success("reason")
    assert breaker.state("reason") == "open"
    breaker.on_failure("reason")
    assert breaker.before_call("reason") == 20.0  # cooldown not restarted


def test_success_on_unknown_key_is_harmless(breaker: CircuitBreaker) -> None:
    breaker.on_success("draft")
    assert breaker.state("draft") == "closed"


def test_keys_are_isolated(breaker: CircuitBreaker) -> None:
    trip(breaker, "reason")
    assert breaker.state("reason") == "open"
    assert breaker.state("swift") == "closed"
    assert breaker.before_call("swift") is None


@pytest.mark.parametrize(("threshold", "cooldown"), [(0, 30.0), (-1, 30.0), (3, 0.0), (3, -1.0)])
def test_validation(clock: FakeClock, threshold: int, cooldown: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        CircuitBreaker(clock, failure_threshold=threshold, cooldown_s=cooldown)
