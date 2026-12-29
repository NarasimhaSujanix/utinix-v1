from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest

from utinix.conduit.errors import Overloaded, Unauthenticated
from utinix.conduit.fakes import (
    FakeCaller,
    FakeClock,
    FakeGateway,
    FakePolicy,
    FakeRequestSink,
)
from utinix.conduit.internal.limits import LIMITS_KEY, parse_limits
from utinix.conduit.ports import Caller, GatewayPort, GatewayRequestRecord
from utinix.cortex.fakes import FakeChatModel
from utinix.cortex.ports import ChatAlias, ChatEvent, Finished, Message, TextDelta

MSGS = [Message("user", "hello there")]
ALICE = FakeCaller("u-1", frozenset({"hr-all-staff"}), "hr")


def test_fake_caller_satisfies_caller() -> None:
    assert isinstance(ALICE, Caller)


def test_fake_clock_moves_only_forward() -> None:
    clock = FakeClock()
    start_mono, start_wall = clock.monotonic(), clock.now()
    clock.advance(2.5)
    assert clock.monotonic() == start_mono + 2.5
    assert (clock.now() - start_wall).total_seconds() == 2.5
    assert clock.now().tzinfo is UTC
    with pytest.raises(ValueError, match="forward"):
        clock.advance(-1)


def test_fake_gateway_satisfies_gateway_port() -> None:
    assert isinstance(FakeGateway(), GatewayPort)


async def collect(gateway: FakeGateway, caller: object) -> list[ChatEvent]:
    return [e async for e in gateway.stream(cast(Caller, caller), ChatAlias.REASON, MSGS)]


async def test_fake_gateway_streams_model_events() -> None:
    gateway = FakeGateway(model=FakeChatModel(script=["two words"]))
    events = await collect(gateway, ALICE)
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["two ", "words"]
    assert isinstance(events[-1], Finished)
    assert gateway.calls == [("u-1", ChatAlias.REASON)]


async def test_fake_gateway_complete_aggregates() -> None:
    gateway = FakeGateway(model=FakeChatModel(script=["all done"]))
    result = await gateway.complete(ALICE, ChatAlias.SWIFT, MSGS)
    assert result.text == "all done"
    assert result.model == "fake-swift"


async def test_fake_gateway_deny_raises_before_first_event() -> None:
    model = FakeChatModel()
    gateway = FakeGateway(model=model, deny=Overloaded(retry_after_s=2))
    stream = gateway.stream(ALICE, ChatAlias.REASON, MSGS)
    with pytest.raises(Overloaded) as info:
        await anext(stream)
    assert info.value.retry_after_s == 2
    assert model.calls == []


@pytest.mark.parametrize("caller", [None, object(), FakeCaller(""), FakeCaller("   ")])
async def test_fake_gateway_rejects_unverified_callers(caller: Any) -> None:
    gateway = FakeGateway()
    with pytest.raises(Unauthenticated):
        await collect(gateway, caller)
    assert gateway.calls == []


async def test_fake_policy_serves_limits_for_any_scope() -> None:
    policy = FakePolicy.with_limits(user_tpm=600, user_burst=50)
    limits = parse_limits(await policy.get(LIMITS_KEY, "department:hr"))
    assert limits.user.capacity == 50
    assert limits.user.refill_per_s == 10
    assert limits.user_requests.capacity == 30  # POL-GW-01's default
    assert policy.calls == [(LIMITS_KEY, "department:hr")]


async def test_fake_policy_overrides_unknown_keys_and_outage() -> None:
    policy = FakePolicy()
    policy.overrides["department:hr"] = {"user_burst_tokens": 1}
    assert await policy.get(LIMITS_KEY, "department:hr") == {"user_burst_tokens": 1}
    with pytest.raises(LookupError):
        await policy.get("gateway.unknown", "department:hr")
    policy.broken = True
    with pytest.raises(ConnectionError):
        await policy.get(LIMITS_KEY, "department:hr")


async def test_fake_request_sink() -> None:
    rec = GatewayRequestRecord(
        request_id=uuid4(),
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        route="general",
        alias="reason",
        model=None,
        user_hmac="0" * 64,
        department=None,
        reserved_tokens=0,
        prompt_tokens=0,
        completion_tokens=0,
        latency_ms=0,
        first_token_ms=None,
        outcome="overloaded",
    )
    sink = FakeRequestSink()
    await sink.write(rec)
    assert sink.records == [rec]
    sink.broken = True
    with pytest.raises(ConnectionError):
        await sink.write(rec)
    assert sink.records == [rec]
