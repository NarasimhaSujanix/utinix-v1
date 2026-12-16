"""Unit tests for lane classification wiring in the async FSM."""

from __future__ import annotations

import pytest

from tests.unit._asserts import (
    assert_answered,
    assert_refused,
    good_chunk,
    good_output,
    make_ports,
    make_request,
    policy_classifier,
    tokens_for,
)
from utinix.weave.api import Lane, LaneDecision
from utinix.weave.fakes import FakeGenerator, FakeLaneClassifier, FakeRetriever
from utinix.weave.internal.fsm import run_chat_answer

pytestmark = pytest.mark.asyncio


async def test_classifier_drives_policy_lane_and_as_of() -> None:
    classifier = policy_classifier(as_of="2024-07-01")
    ports = make_ports(
        classifier=classifier,
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for("ok")],
            outputs=[good_output()],
        ),
    )
    req = make_request(query="What is maternity leave as of July 2024?")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert classifier.queries == ["What is maternity leave as of July 2024?"]


async def test_classifier_out_of_scope_refuses_without_generating() -> None:
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE))
    generator = FakeGenerator(token_batches=[tokens_for("x")], outputs=[good_output()])
    ports = make_ports(
        classifier=classifier,
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    req = make_request(query="tell me a joke")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")
    assert generator.stream_calls == 0


async def test_classifier_chit_chat_refuses() -> None:
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT))
    ports = make_ports(
        classifier=classifier,
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(token_batches=[tokens_for("x")], outputs=[good_output()]),
    )
    req = make_request(query="hi")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")


async def test_explicit_lane_override_skips_classifier() -> None:
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE))
    ports = make_ports(
        classifier=classifier,
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for("ok")],
            outputs=[good_output()],
        ),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert classifier.queries == []
