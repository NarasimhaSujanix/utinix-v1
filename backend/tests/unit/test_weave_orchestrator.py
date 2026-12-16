"""Unit tests for the async CH-32 orchestrator FSM."""

from __future__ import annotations

import pytest

from tests.unit._asserts import (
    assert_answered,
    assert_refused,
    bad_output,
    good_chunk,
    good_output,
    make_ports,
    make_request,
    policy_classifier,
    tokens_for,
)
from utinix.weave.api import Lane
from utinix.weave.fakes import FakeGenerator, FakeRetriever
from utinix.weave.internal.fsm import run_chat_answer

pytestmark = pytest.mark.asyncio


async def test_fsm_returns_verified_answer() -> None:
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for("Eligible staff get 180 days.")],
            outputs=[good_output()],
        ),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)


async def test_fsm_regenerates_once_then_answers() -> None:
    generator = FakeGenerator(
        token_batches=[
            tokens_for("first"),
            tokens_for("second"),
        ],
        outputs=[bad_output(), good_output()],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert generator.parse_calls == 2


async def test_fsm_refuses_after_second_invalid_answer() -> None:
    generator = FakeGenerator(
        token_batches=[tokens_for("a"), tokens_for("b")],
        outputs=[bad_output(), bad_output()],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert generator.parse_calls == 2


async def test_fsm_refuses_when_no_evidence() -> None:
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[]),
        generator=FakeGenerator(outputs=[good_output()]),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
