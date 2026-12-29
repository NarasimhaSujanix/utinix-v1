"""The gateway end to end against fakes: admission order, load shedding, settlement, I-1, I-2."""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from typing import Any, Literal, cast

import anyio
import pytest

from tests.unit.conduit.conftest import KEY, MakeGateway, ScriptedModel, SlowSink, log_lines
from utinix.conduit.api import Gateway, estimate_prompt_tokens, estimate_text_tokens
from utinix.conduit.config import general_route
from utinix.conduit.errors import (
    AliasNotAllowed,
    CircuitOpen,
    DepartmentBudgetExceeded,
    GatewayError,
    InvalidRequest,
    NoOutsideModelKey,
    Overloaded,
    PolicyUnavailable,
    RateLimited,
    RequestLimited,
    RequestLogUnavailable,
    RequestTooLarge,
    Unauthenticated,
    UpstreamBadOutput,
    UpstreamError,
    UpstreamTimeout,
    UpstreamUnavailable,
    UserBudgetExceeded,
)
from utinix.conduit.fakes import (
    FakeCaller,
    FakeClock,
    FakeDepartmentKeys,
    FakePolicy,
    FakeRequestSink,
)
from utinix.conduit.internal.audit import user_hmac
from utinix.conduit.ports import Caller, GatewayPort, Route
from utinix.cortex.errors import (
    BudgetExceeded,
    CortexError,
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
)
from utinix.cortex.ports import (
    ChatAlias,
    ChatEvent,
    Finished,
    Message,
    OutputSchema,
    TextDelta,
    Usage,
)

USER = FakeCaller("u-1", department="billing")
MSGS = [Message("user", "hi")]
PROMPT_ESTIMATE = estimate_prompt_tokens(MSGS)


async def drain(
    gw: Gateway,
    caller: Caller = USER,
    alias: ChatAlias = ChatAlias.REASON,
    messages: Sequence[Message] = MSGS,
    **kw: Any,
) -> list[ChatEvent]:
    return [e async for e in gw.stream(caller, alias, messages, **kw)]


async def collect_into(stream: AsyncIterator[ChatEvent], seen: list[ChatEvent]) -> None:
    async for event in stream:
        seen.append(event)


def as_generator(gw: Gateway, **kw: Any) -> AsyncGenerator[ChatEvent]:
    return cast("AsyncGenerator[ChatEvent]", gw.stream(USER, ChatAlias.REASON, MSGS, **kw))


def set_limits(policy: FakePolicy, **limits: int) -> None:
    policy.limits = FakePolicy.with_limits(**limits).limits


# ------------------------------------------------------------------ happy path


def test_gateway_satisfies_the_port(make_gateway: MakeGateway) -> None:
    assert isinstance(make_gateway(), GatewayPort)


async def test_streams_cortex_events_unchanged_and_writes_one_metadata_row(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    gw = make_gateway()

    events = await drain(gw)

    assert events == [
        TextDelta("Hello "),
        TextDelta("there"),
        Finished("stop", Usage(40, 2), "fake-reason"),
    ]
    assert model.calls == [(ChatAlias.REASON, 1024)]
    (rec,) = sink.records
    assert rec.outcome == "ok"
    assert (rec.alias, rec.model, rec.route) == ("reason", "fake-reason", "general")
    assert (rec.prompt_tokens, rec.completion_tokens) == (40, 2)
    assert rec.reserved_tokens == PROMPT_ESTIMATE + 1024
    assert rec.user_hmac == user_hmac(KEY, "u-1")
    assert rec.department == "billing"
    assert rec.first_token_ms is not None
    assert rec.started_at.tzinfo is not None
    assert gw.in_flight == 0
    assert model.closed == 1


async def test_max_tokens_is_passed_to_cortex_and_reserved(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    await drain(make_gateway(), max_tokens=100)

    assert model.calls == [(ChatAlias.REASON, 100)]
    assert sink.records[0].reserved_tokens == PROMPT_ESTIMATE + 100


async def test_complete_aggregates_the_stream(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    result = await make_gateway().complete(USER, ChatAlias.SWIFT, MSGS)

    assert result.text == "Hello there"
    assert (result.finish_reason, result.model) == ("stop", "fake-swift")
    assert model.calls == [(ChatAlias.SWIFT, 256)]


def test_prompt_estimate_is_pessimistic_per_message() -> None:
    assert estimate_prompt_tokens([Message("user", "abcdef")]) == 2 + 8
    assert estimate_prompt_tokens([Message("system", "a"), Message("user", "")]) == 1 + 8 + 8


# ------------------------------------------------------------------ identity, invariant I-2, input


@pytest.mark.parametrize("caller", [None, FakeCaller(""), FakeCaller("   "), object()])
async def test_unverified_caller_is_rejected_before_any_work(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink, caller: object
) -> None:
    with pytest.raises(Unauthenticated) as info:
        await drain(make_gateway(), caller=cast("Caller", caller))

    assert info.value.http_status == 401
    assert model.calls == []
    assert sink.records == []


@pytest.mark.parametrize(
    "bad",
    [
        {"messages": []},
        {"messages": [Message("user", "x")] * 65},
        {"messages": [Message("user", "x" * 200_001)]},
        {"max_tokens": 0},
        {"max_tokens": 1025},
        {"max_tokens": True},
        {"max_tokens": 5.5},
        {"alias": "reason"},
    ],
    ids=[
        "no-messages",
        "too-many",
        "too-long",
        "zero-max",
        "above-cap",
        "bool-max",
        "float-max",
        "str-alias",
    ],
)
async def test_invalid_input_is_rejected_before_policy_or_model(
    make_gateway: MakeGateway,
    model: ScriptedModel,
    policy: FakePolicy,
    sink: FakeRequestSink,
    bad: dict[str, Any],
) -> None:
    with pytest.raises(InvalidRequest) as info:
        await drain(make_gateway(), **bad)

    assert info.value.http_status == 400
    assert model.calls == []
    assert policy.calls == []
    (rec,) = sink.records
    assert rec.outcome == "invalid_request"
    assert rec.reserved_tokens == 0


async def test_alias_outside_the_route_is_forbidden(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    gw = make_gateway(route=Route("general", frozenset({ChatAlias.REASON})))

    with pytest.raises(AliasNotAllowed) as info:
        await drain(gw, alias=ChatAlias.DRAFT)

    assert info.value.http_status == 403
    assert model.calls == []
    assert sink.records[0].outcome == "forbidden"


# ------------------------------------------------------------------ policy and token buckets


async def test_policy_failure_denies_fail_closed(
    make_gateway: MakeGateway, model: ScriptedModel, policy: FakePolicy, sink: FakeRequestSink
) -> None:
    policy.broken = True

    with pytest.raises(PolicyUnavailable) as info:
        await drain(make_gateway())

    assert info.value.http_status == 503
    assert model.calls == []
    assert sink.records[0].outcome == "policy_unavailable"


async def test_unused_reservation_is_refunded(
    make_gateway: MakeGateway, model: ScriptedModel, policy: FakePolicy, sink: FakeRequestSink
) -> None:
    reserve = PROMPT_ESTIMATE + 100
    set_limits(policy, user_tpm=1, user_burst=2 * reserve - 1)  # no refill: the clock is frozen
    model.usage = Usage(1, 1)
    gw = make_gateway()

    for _ in range(5):  # without refunds the second request would not fit
        await drain(gw, max_tokens=100)

    assert [r.outcome for r in sink.records] == ["ok"] * 5


async def test_exhausted_user_bucket_returns_429_with_exact_retry_after(
    make_gateway: MakeGateway, clock: FakeClock, policy: FakePolicy, sink: FakeRequestSink
) -> None:
    reserve = PROMPT_ESTIMATE + 1024
    set_limits(policy, user_tpm=60, user_burst=reserve)  # refills 1 token per second
    gw = make_gateway()
    await drain(gw)  # uses 40 + 2 = 42, so 42 tokens short for the next reservation

    with pytest.raises(RateLimited) as info:
        await drain(gw)

    assert (info.value.http_status, info.value.retry_after_s) == (429, 42)
    assert sink.records[-1].outcome == "rate_limited"
    assert sink.records[-1].reserved_tokens == 0
    clock.advance(42)
    await drain(gw)
    assert sink.records[-1].outcome == "ok"


async def test_request_that_can_never_fit_is_413_without_retry(
    make_gateway: MakeGateway, model: ScriptedModel, policy: FakePolicy
) -> None:
    set_limits(policy, user_burst=PROMPT_ESTIMATE + 1023)

    with pytest.raises(RequestTooLarge) as info:
        await drain(make_gateway())

    assert (info.value.http_status, info.value.retry_after_s) == (413, None)
    assert model.calls == []


async def test_department_bucket_is_shared_and_all_or_nothing(
    make_gateway: MakeGateway, policy: FakePolicy
) -> None:
    set_limits(policy, department_tpm=1, department_burst=PROMPT_ESTIMATE + 1024)
    gw = make_gateway()
    await drain(gw, caller=FakeCaller("alice", department="billing"))

    with pytest.raises(RateLimited):
        await drain(gw, caller=FakeCaller("bob", department="billing"))
    await drain(gw, caller=FakeCaller("carol", department="metering"))
    await drain(gw, caller=FakeCaller("dave"))  # no department: the shared "unassigned" pool
    with pytest.raises(RateLimited):
        await drain(gw, caller=FakeCaller("erin", department=None))


# ------------------------------------------------------------------ questions a minute (POL-GW-01)


async def test_the_31st_question_in_a_minute_is_429_and_swift_calls_are_not_counted(
    make_gateway: MakeGateway, clock: FakeClock, sink: FakeRequestSink
) -> None:
    gw = make_gateway()
    for _ in range(30):
        await drain(gw, alias=ChatAlias.SWIFT)  # sorting and rewrite: part of the question
        await drain(gw)  # the answer: one question

    with pytest.raises(RequestLimited) as info:
        await drain(gw)

    # Same code and "retry in N s" as the token limit: 30 a minute refills one every 2 s.
    assert (info.value.http_status, info.value.retry_after_s) == (429, 2)
    assert info.value.code == "rate_limited"
    assert sink.records[-1].outcome == "rate_limited"
    assert sink.records[-1].reserved_tokens == 0  # refused before any token was reserved
    await drain(gw, alias=ChatAlias.SWIFT)  # not a question, so still served
    await drain(gw, caller=FakeCaller("u-2", department="billing"))  # per user, not shared
    clock.advance(2)
    await drain(gw)
    assert sink.records[-1].outcome == "ok"


async def test_a_regenerated_answer_is_not_a_second_question(make_gateway: MakeGateway) -> None:
    gw = make_gateway()
    for _ in range(30):
        await drain(gw)  # the first answer to a question: counted
        await drain(gw, new_question=False)  # Weave regenerates it: the same question

    with pytest.raises(RequestLimited):
        await drain(gw)


async def test_a_question_refused_before_it_is_sent_is_given_back(
    make_gateway: MakeGateway, policy: FakePolicy
) -> None:
    set_limits(policy, user_rpm=1, user_burst=PROMPT_ESTIMATE + 100)  # the clock is frozen
    gw = make_gateway()
    for _ in range(3):
        with pytest.raises(RequestTooLarge):  # 1024 output tokens never fit: never sent
            await drain(gw)

    await drain(gw, max_tokens=100)  # the one question this minute is still there
    with pytest.raises(RequestLimited):
        await drain(gw, max_tokens=100)


# ------------------------------------------------------------------ outside models (ADR 0030)


async def test_the_9th_claude_answer_at_once_is_shed_and_our_models_are_not(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    gate = asyncio.Event()
    model.gate, model.started_target = gate, 8
    gw = make_gateway(route=general_route(external=True), external_models=True)
    claude = [
        asyncio.create_task(
            drain(gw, caller=FakeCaller(f"c-{i}", department="ops"), alias=ChatAlias.CLAUDE)
        )
        for i in range(8)
    ]
    await asyncio.wait_for(model.started.wait(), timeout=5)

    with pytest.raises(Overloaded) as info:  # refused at once, not queued at the proxy
        await drain(gw, caller=FakeCaller("c-9", department="ops"), alias=ChatAlias.CLAUDE)

    assert info.value.retry_after_s == 2
    assert gw.in_flight == 8
    gate.set()
    await drain(gw, caller=FakeCaller("r-1", department="ops"))  # our model: not Claude's cap
    await asyncio.gather(*claude)
    assert Counter(r.outcome for r in sink.records) == {"ok": 9, "overloaded": 1}
    assert gw.in_flight == 0
    await drain(gw, caller=FakeCaller("c-9", department="ops"), alias=ChatAlias.CLAUDE)


async def test_claude_pauses_while_the_request_log_cannot_be_written(
    make_gateway: MakeGateway, sink: FakeRequestSink, clock: FakeClock
) -> None:
    gw = make_gateway(route=general_route(external=True), external_models=True)
    claude = FakeCaller("c-1", department="ops")
    sink.broken = True
    await drain(gw, caller=claude)  # our own model: served; its row is lost

    with pytest.raises(RequestLogUnavailable) as info:  # nothing leaves without a record
        await drain(gw, caller=claude, alias=ChatAlias.CLAUDE)

    assert (info.value.code, info.value.http_status) == ("model_unavailable", 503)
    assert info.value.retry_after_s == 30  # a hint: one breaker cooldown
    await drain(gw, caller=claude)  # our own model still answers
    clock.advance(3600)
    with pytest.raises(RequestLogUnavailable):  # time alone does not end the pause
        await drain(gw, caller=claude, alias=ChatAlias.CLAUDE)

    sink.broken = False
    with pytest.raises(RequestLogUnavailable):  # still refused, but this refusal's row is written
        await drain(gw, caller=claude, alias=ChatAlias.CLAUDE)
    await drain(gw, caller=claude, alias=ChatAlias.CLAUDE)  # so the pause is over
    assert [(r.alias, r.outcome) for r in sink.records] == [
        ("claude", "unavailable"),
        ("claude", "ok"),
    ]


# ------------------------------------------------------------------ LiteLLM budgets (#578)
KEYS = FakeDepartmentKeys(
    {
        ("billing", False): "sk-billing",
        ("billing", True): "sk-billing-ext",
        ("ops", False): "sk-ops",
    }
)


async def test_each_call_carries_the_users_hmac_and_the_department_key(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    gw = make_gateway(route=general_route(external=True), external_models=True, keys=KEYS)
    await drain(gw)
    await drain(gw, alias=ChatAlias.CLAUDE)
    await drain(gw, caller=FakeCaller("u-2", department="hr"))  # no key yet: the default key

    tags = [(t.user, t.key) for t in model.tags if t is not None]
    assert tags == [
        (user_hmac(KEY, "u-1"), "sk-billing"),
        (user_hmac(KEY, "u-1"), "sk-billing-ext"),
        (user_hmac(KEY, "u-2"), None),
    ]
    assert all("u-1" not in user and "u-2" not in user for user, _ in tags)  # I-1


async def test_a_department_without_an_outside_key_cannot_use_claude(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    gw = make_gateway(route=general_route(external=True), external_models=True, keys=KEYS)
    with pytest.raises(NoOutsideModelKey) as info:
        await drain(gw, caller=FakeCaller("o-1", department="ops"), alias=ChatAlias.CLAUDE)

    assert (info.value.code, info.value.http_status) == ("alias_not_allowed", 403)
    assert model.calls == []  # nothing left the box
    assert sink.records[-1].outcome == "forbidden"


async def test_without_a_key_file_every_call_uses_the_default_key(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    gw = make_gateway(route=general_route(external=True), external_models=True)
    await drain(gw, caller=FakeCaller("o-1", department="ops"), alias=ChatAlias.CLAUDE)
    assert [t.key for t in model.tags if t is not None] == [None]


@pytest.mark.parametrize(
    ("scope", "code"),
    [("user", "user_budget_exceeded"), ("department", "department_budget_exceeded")],
)
async def test_a_spent_budget_reaches_the_chat_as_its_own_code(
    make_gateway: MakeGateway,
    model: ScriptedModel,
    sink: FakeRequestSink,
    scope: Literal["user", "department"],
    code: str,
) -> None:
    model.fail, model.fail_at = BudgetExceeded("reason: spent", scope=scope), 0
    gw = make_gateway(keys=KEYS)
    with pytest.raises(GatewayError) as info:
        await drain(gw)

    assert isinstance(info.value, UserBudgetExceeded | DepartmentBudgetExceeded)
    assert (info.value.code, info.value.http_status) == (code, 429)
    assert sink.records[-1].outcome == "rate_limited"  # the log's fixed outcomes


# ------------------------------------------------------------------ load shedding (P0 "done")


async def test_load_shed_at_48_concurrent_admits_32_and_sheds_16(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    gate = asyncio.Event()
    model.gate, model.started_target = gate, 32
    gw = make_gateway()
    tasks = [
        asyncio.create_task(drain(gw, caller=FakeCaller(f"u-{i}", department="ops")))
        for i in range(48)
    ]

    await asyncio.wait_for(model.started.wait(), timeout=5)
    assert gw.in_flight == 32
    gate.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)

    shed = [r for r in results if isinstance(r, Overloaded)]
    served = [r for r in results if isinstance(r, list)]
    assert (len(served), len(shed)) == (32, 16)
    assert all((e.http_status, e.retry_after_s) == (429, 2) for e in shed)
    assert all(
        e.sse_error() == {"type": "error", "code": "overloaded", "retry_after_s": 2} for e in shed
    )
    assert len(model.calls) == 32
    assert gw.in_flight == 0
    assert Counter(r.outcome for r in sink.records) == {"ok": 32, "overloaded": 16}
    assert all(r.prompt_tokens == 0 for r in sink.records if r.outcome == "overloaded")


# ------------------------------------------------------------------ disconnects and settlement


async def test_client_disconnect_mid_stream_settles_partial_usage_and_closes_upstream(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.gate, model.gate_at = asyncio.Event(), 1  # hold after the first delta
    gw = make_gateway()
    stream = as_generator(gw)

    assert await anext(stream) == TextDelta("Hello ")
    assert gw.in_flight == 1
    await stream.aclose()

    (rec,) = sink.records
    assert rec.outcome == "cancelled"
    assert (rec.prompt_tokens, rec.completion_tokens) == (PROMPT_ESTIMATE, 2)
    assert gw.in_flight == 0
    assert model.closed == 1


async def test_cancelled_task_before_first_token_releases_everything(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.gate, model.started_target = asyncio.Event(), 1
    gw = make_gateway()
    task = asyncio.create_task(drain(gw))
    await asyncio.wait_for(model.started.wait(), timeout=5)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    (rec,) = sink.records
    assert rec.outcome == "cancelled"
    assert (rec.prompt_tokens, rec.completion_tokens) == (PROMPT_ESTIMATE, 0)
    assert rec.first_token_ms is None
    assert gw.in_flight == 0
    assert model.closed == 1


async def test_client_leaving_right_after_finished_counts_as_ok(
    make_gateway: MakeGateway, sink: FakeRequestSink
) -> None:
    stream = as_generator(make_gateway())
    async for event in stream:
        if isinstance(event, Finished):
            break
    await stream.aclose()

    assert sink.records[0].outcome == "ok"
    assert (sink.records[0].prompt_tokens, sink.records[0].completion_tokens) == (40, 2)


async def test_missing_usage_is_charged_from_estimates(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.usage = Usage(0, 0)

    await drain(make_gateway())

    rec = sink.records[0]
    assert (rec.outcome, rec.prompt_tokens, rec.completion_tokens) == ("ok", PROMPT_ESTIMATE, 4)


async def test_stream_without_finished_is_bad_output(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.finish = False

    with pytest.raises(UpstreamBadOutput):
        await drain(make_gateway())

    assert sink.records[0].outcome == "bad_output"


async def test_backstop_deadline_times_out_a_silent_upstream(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.gate = asyncio.Event()  # never set: the upstream never answers
    gw = make_gateway(generation_timeout_s=0.01)

    with pytest.raises(UpstreamTimeout) as info:
        await drain(gw)

    assert info.value.http_status == 504
    assert sink.records[0].outcome == "timeout"
    assert gw.in_flight == 0
    assert model.closed == 1


# ------------------------------------------------------------------ upstream failures


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ModelTimeout("upstream SECRET"), UpstreamTimeout),
        (ModelUnavailable("upstream SECRET"), UpstreamUnavailable),
        (ModelOverloaded("upstream SECRET", retry_after_s=3.2), Overloaded),
        (InvalidModelOutput("upstream SECRET"), UpstreamBadOutput),
        (CortexError("upstream SECRET"), UpstreamError),
        (RuntimeError("upstream SECRET"), UpstreamError),
    ],
)
async def test_upstream_failures_map_to_typed_errors_and_charge_what_streamed(
    make_gateway: MakeGateway,
    model: ScriptedModel,
    sink: FakeRequestSink,
    error: Exception,
    expected: type[GatewayError],
) -> None:
    model.fail, model.fail_at = error, 1

    with pytest.raises(expected) as info:
        await drain(make_gateway())

    assert info.value.retry_after_s == (4 if expected is Overloaded else None)
    assert info.value.__cause__ is error
    assert "SECRET" not in str(info.value)
    rec = sink.records[0]
    assert rec.outcome == expected.outcome
    assert (rec.prompt_tokens, rec.completion_tokens) == (PROMPT_ESTIMATE, 2)
    assert model.closed == 1


async def test_failure_before_any_output_charges_nothing(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.fail = ModelUnavailable("down")

    with pytest.raises(UpstreamUnavailable):
        await drain(make_gateway())

    assert (sink.records[0].prompt_tokens, sink.records[0].completion_tokens) == (0, 0)


# ------------------------------------------------------------------ circuit breaker


async def test_circuit_opens_after_consecutive_failures_and_recovers(
    make_gateway: MakeGateway, model: ScriptedModel, clock: FakeClock, sink: FakeRequestSink
) -> None:
    model.fail = ModelUnavailable("down")
    gw = make_gateway(circuit_failure_threshold=2, circuit_cooldown_s=30)
    for _ in range(2):
        with pytest.raises(UpstreamUnavailable):
            await drain(gw)

    with pytest.raises(CircuitOpen) as info:
        await drain(gw)

    assert (info.value.http_status, info.value.code, info.value.retry_after_s) == (
        503,
        "model_unavailable",
        30,
    )
    assert len(model.calls) == 2
    assert sink.records[-1].outcome == "circuit_open"
    assert gw.in_flight == 0
    clock.advance(30)
    model.fail = None
    await drain(gw)  # the half-open trial succeeds and closes the circuit
    await drain(gw)
    assert len(model.calls) == 4


async def test_circuit_is_per_model_server_not_per_alias(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    model.fail = ModelTimeout("slow")
    gw = make_gateway(
        circuit_failure_threshold=1,
        alias_server={ChatAlias.REASON: "a", ChatAlias.DRAFT: "a", ChatAlias.SWIFT: "b"},
    )
    with pytest.raises(UpstreamTimeout):
        await drain(gw, alias=ChatAlias.REASON)

    with pytest.raises(CircuitOpen):  # same server: one dead server fails every alias on it
        await drain(gw, alias=ChatAlias.DRAFT)
    model.fail = None
    await drain(gw, alias=ChatAlias.SWIFT)  # another server is unaffected


async def test_by_default_all_chat_aliases_share_the_reason_server_breaker(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    model.fail = ModelUnavailable("down")
    gw = make_gateway(circuit_failure_threshold=2)
    with pytest.raises(UpstreamUnavailable):
        await drain(gw, alias=ChatAlias.REASON)
    with pytest.raises(UpstreamUnavailable):
        await drain(gw, alias=ChatAlias.SWIFT)

    with pytest.raises(CircuitOpen):
        await drain(gw, alias=ChatAlias.DRAFT)


async def test_overload_does_not_reset_the_failure_count(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    gw = make_gateway(circuit_failure_threshold=2)
    for error in (ModelTimeout("slow"), ModelOverloaded("busy"), ModelTimeout("slow")):
        model.fail = error
        with pytest.raises(GatewayError):
            await drain(gw)

    with pytest.raises(CircuitOpen):
        await drain(gw)


async def test_a_denied_request_never_spends_the_half_open_trial(
    make_gateway: MakeGateway, model: ScriptedModel, clock: FakeClock, policy: FakePolicy
) -> None:
    policy.overrides["department:tiny"] = FakePolicy.with_limits(department_burst=10).limits
    model.fail = ModelUnavailable("down")
    gw = make_gateway(circuit_failure_threshold=1, circuit_cooldown_s=30)
    with pytest.raises(UpstreamUnavailable):
        await drain(gw)
    clock.advance(30)
    model.fail = None

    with pytest.raises(RequestTooLarge):  # denied by its bucket before reaching the breaker
        await drain(gw, caller=FakeCaller("small", department="tiny"))
    await drain(gw)  # so the trial is still free for the next request

    assert len(model.calls) == 2


# ------------------------------------------------------------------ request log and I-1


async def test_a_broken_request_log_does_not_fail_a_finished_answer(
    make_gateway: MakeGateway, sink: FakeRequestSink, pulse_log: Any
) -> None:
    sink.broken = True

    events = await drain(make_gateway())

    assert isinstance(events[-1], Finished)
    assert "conduit.request_log_failed" in [line["event"] for line in log_lines(pulse_log)]


async def test_no_content_or_identity_reaches_logs_records_or_errors(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink, pulse_log: Any
) -> None:
    canary = "Aadhaar of Ravi Kumar is on file"
    caller = FakeCaller("ravi.kumar@utility.example", department="billing")
    model.texts = [canary]
    gw = make_gateway()
    await drain(gw, caller=caller, messages=[Message("user", canary)])
    model.fail = ModelTimeout(canary)

    with pytest.raises(UpstreamTimeout) as info:
        await drain(gw, caller=caller, messages=[Message("user", canary)])

    lines = log_lines(pulse_log)
    blob = (
        pulse_log.getvalue() + repr(sink.records) + str(info.value) + repr(info.value.sse_error())
    )
    for needle in ("Aadhaar", "Ravi", "ravi.kumar"):
        assert needle not in blob
    outcomes = [line.get("utinix.outcome") for line in lines if line["event"] == "conduit.request"]
    assert outcomes == ["ok", "timeout"]


# ------------------------------------------------------------------ review findings, pinned


async def test_row_survives_a_level_triggered_cancel_mid_stream(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    slow = SlowSink()
    model.gate, model.gate_at = asyncio.Event(), 1
    gw = make_gateway(request_sink=slow)

    with anyio.CancelScope() as scope:  # FastAPI cancels like this when a client disconnects
        async for _ in gw.stream(USER, ChatAlias.REASON, MSGS):
            scope.cancel()
    await gw.flush()

    assert [r.outcome for r in slow.records] == ["cancelled"]
    assert gw.in_flight == 0
    assert model.closed == 1


async def test_row_survives_aclose_inside_a_cancelled_scope(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    slow = SlowSink()
    model.gate, model.gate_at = asyncio.Event(), 1
    gw = make_gateway(request_sink=slow)
    stream = as_generator(gw)
    await anext(stream)

    with anyio.CancelScope() as scope:
        scope.cancel()
        await stream.aclose()
    await gw.flush()

    assert [r.outcome for r in slow.records] == ["cancelled"]
    assert gw.in_flight == 0


async def test_a_hung_request_log_store_cannot_hold_up_the_answer(
    make_gateway: MakeGateway, pulse_log: Any
) -> None:
    gw = make_gateway(request_sink=SlowSink(hang=True), request_log_timeout_s=0.01)

    events = await drain(gw)

    assert isinstance(events[-1], Finished)
    failed = [
        line for line in log_lines(pulse_log) if line["event"] == "conduit.request_log_failed"
    ]
    assert [line.get("error.type") for line in failed] == ["TimeoutError"]


async def test_a_hung_policy_store_fails_closed(
    make_gateway: MakeGateway, model: ScriptedModel, policy: FakePolicy
) -> None:
    policy.hang = True

    with pytest.raises(PolicyUnavailable):
        await drain(make_gateway(policy_timeout_s=0.01))

    assert model.calls == []


async def test_a_cancelled_half_open_trial_frees_the_breaker_at_once(
    make_gateway: MakeGateway, model: ScriptedModel, clock: FakeClock
) -> None:
    model.fail = ModelUnavailable("down")
    gw = make_gateway(circuit_failure_threshold=1, circuit_cooldown_s=30)
    with pytest.raises(UpstreamUnavailable):
        await drain(gw)
    clock.advance(30)
    model.fail, model.gate, model.started_target = None, asyncio.Event(), 2
    trial = asyncio.create_task(drain(gw))
    await asyncio.wait_for(model.started.wait(), timeout=5)

    trial.cancel()
    with pytest.raises(asyncio.CancelledError):
        await trial
    model.gate = None

    await drain(gw)  # not CircuitOpen: the abandoned trial no longer holds the slot
    assert len(model.calls) == 3


async def test_a_cancelled_stream_is_never_billed_past_the_output_cap(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.texts, model.gate, model.gate_at = ["x" * 2_000, "y"], asyncio.Event(), 1
    gw = make_gateway()
    stream = cast("AsyncGenerator[ChatEvent]", gw.stream(USER, ChatAlias.SWIFT, MSGS))

    await anext(stream)
    await stream.aclose()

    rec = sink.records[0]
    assert (rec.outcome, rec.completion_tokens) == ("cancelled", 256)
    assert rec.prompt_tokens + rec.completion_tokens <= rec.reserved_tokens


async def test_an_unexpected_error_logs_one_request_event_and_one_error_event(
    make_gateway: MakeGateway, model: ScriptedModel, pulse_log: Any
) -> None:
    model.fail = RuntimeError("boom")

    with pytest.raises(UpstreamError):
        await drain(make_gateway())

    events = [line["event"] for line in log_lines(pulse_log)]
    assert events.count("conduit.request") == 1
    assert events.count("conduit.unexpected_error") == 1


# ------------------------------------------------------------------ PR #35 review (Cortex side)


SCHEMA = OutputSchema("answer", {"type": "object"})


async def test_structured_output_that_parses_streams_normally(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.texts = ['{"answer": ', '"yes"}']

    result = await make_gateway().complete(USER, ChatAlias.REASON, MSGS, output=SCHEMA)

    assert result.text == '{"answer": "yes"}'
    assert sink.records[0].outcome == "ok"


@pytest.mark.parametrize(
    ("texts", "finish_reason"),
    [(['{"answer": ', '"ye'], "stop"), (['{"answer": "yes"}'], "length")],
    ids=["invalid-json", "cut-at-max-tokens"],
)
async def test_bad_structured_output_never_reaches_the_caller_as_finished(
    make_gateway: MakeGateway,
    model: ScriptedModel,
    sink: FakeRequestSink,
    texts: list[str],
    finish_reason: str,
) -> None:
    model.texts, model.finish_reason = texts, finish_reason
    gw = make_gateway()
    seen: list[ChatEvent] = []

    with pytest.raises(UpstreamBadOutput):
        await collect_into(gw.stream(USER, ChatAlias.REASON, MSGS, output=SCHEMA), seen)
    with pytest.raises(UpstreamBadOutput):
        await gw.complete(USER, ChatAlias.REASON, MSGS, output=SCHEMA)

    assert not any(isinstance(e, Finished) for e in seen)
    assert [r.outcome for r in sink.records] == ["bad_output", "bad_output"]
    assert sink.records[0].prompt_tokens == 40  # Cortex's real usage is still charged


async def test_length_without_a_schema_is_a_normal_answer(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink
) -> None:
    model.finish_reason = "length"

    await drain(make_gateway())

    assert sink.records[0].outcome == "ok"


@pytest.mark.parametrize("max_tokens", [1, 2048])
async def test_draft_limit_at_or_below_its_thinking_budget_is_400(
    make_gateway: MakeGateway, model: ScriptedModel, sink: FakeRequestSink, max_tokens: int
) -> None:
    with pytest.raises(InvalidRequest):
        await drain(make_gateway(), alias=ChatAlias.DRAFT, max_tokens=max_tokens)

    assert model.calls == []
    assert sink.records[0].outcome == "invalid_request"


async def test_draft_limit_above_its_thinking_budget_is_sent(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    await drain(make_gateway(), alias=ChatAlias.DRAFT, max_tokens=2049)

    assert model.calls == [(ChatAlias.DRAFT, 2049)]


async def test_overload_without_retry_after_from_vllm_falls_back_to_config(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    model.fail = ModelOverloaded("busy", retry_after_s=None)

    with pytest.raises(Overloaded) as info:
        await drain(make_gateway())

    assert info.value.retry_after_s == 2
    assert info.value.sse_error() == {"type": "error", "code": "overloaded", "retry_after_s": 2}


def test_non_ascii_text_is_estimated_at_one_token_per_character() -> None:
    assert estimate_text_tokens("abcdef") == 2
    assert estimate_text_tokens("नमस्ते") == 6
    assert estimate_text_tokens("ok नमस्ते") == 1 + 6


async def test_prompt_beyond_the_context_window_is_400_not_502(
    make_gateway: MakeGateway, model: ScriptedModel
) -> None:
    gw = make_gateway()
    fits = [Message("user", "अ" * (32_768 - 1024 - 8))]  # fills the window with reason's cap
    too_long = [Message("user", "अ" * (32_768 - 1024 - 7))]

    await drain(gw, messages=fits)
    with pytest.raises(InvalidRequest):
        await drain(gw, messages=too_long)

    assert len(model.calls) == 1


# ------------------------------------------------------------------ chat message id (#560)
async def test_the_chat_message_id_is_stored_on_the_row(
    make_gateway: MakeGateway, sink: FakeRequestSink
) -> None:
    """Traces join model calls to their chat answer by this id, not by user + time window."""
    message_id = uuid.uuid4()

    await drain(make_gateway(), message_id=message_id)

    (rec,) = sink.records
    assert rec.message_id == message_id


async def test_a_refused_call_still_carries_the_message_id(
    make_gateway: MakeGateway, sink: FakeRequestSink
) -> None:
    message_id = uuid.uuid4()

    with pytest.raises(InvalidRequest):
        await drain(make_gateway(), messages=[], message_id=message_id)

    assert sink.records[0].message_id == message_id


async def test_complete_passes_the_message_id_through(
    make_gateway: MakeGateway, sink: FakeRequestSink
) -> None:
    message_id = uuid.uuid4()

    await make_gateway().complete(USER, ChatAlias.REASON, MSGS, message_id=message_id)

    assert sink.records[0].message_id == message_id


async def test_calls_outside_a_chat_answer_have_no_message_id(
    make_gateway: MakeGateway, sink: FakeRequestSink
) -> None:
    await drain(make_gateway())

    assert sink.records[0].message_id is None
