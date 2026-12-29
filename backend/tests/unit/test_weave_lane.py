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
    """#510 item 4: out_of_scope still refuses when the fail-closed retrieval guard
    finds no evidence above the sufficiency threshold (score below 0.45)."""
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE))
    generator = FakeGenerator(token_batches=[tokens_for("x")], outputs=[good_output()])
    ports = make_ports(
        classifier=classifier,
        retriever=FakeRetriever(chunks=[good_chunk(score=0.1)]),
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


# #510 item 4: I-4 fail-closed guard. A utility question the classifier mis-routed to
# OUT_OF_SCOPE (EX-14 bid compare, EX-24 AT&C formula, EX-33 OCR accuracy) would be
# answered by general chat with no citations. The FSM must trial-retrieve against
# policy and, when the sufficiency threshold is cleared, take over as grounded.


async def test_out_of_scope_falls_back_to_policy_when_retrieval_is_sufficient() -> None:
    """EX-14 / EX-24 / EX-33: classifier says out_of_scope but documents cover it."""
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE))
    retriever = FakeRetriever(chunks=[good_chunk(score=0.9)])
    ports = make_ports(
        classifier=classifier,
        retriever=retriever,
        generator=FakeGenerator(token_batches=[tokens_for("ok")], outputs=[good_output()]),
    )
    req = make_request(query="Compare the three handheld bids (QCBS 70/30).")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    # Trial retrieval ran, and the policy retrieval reused it: one call, not two.
    assert len(retriever.queries) == 1


async def test_out_of_scope_without_sufficient_evidence_stays_out_of_scope() -> None:
    """A truly unrelated question still refuses out_of_scope; no false policy pivot."""
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE))
    retriever = FakeRetriever(chunks=[good_chunk(score=0.1)])  # below default 0.45
    generator = FakeGenerator(token_batches=[tokens_for("x")], outputs=[good_output()])
    ports = make_ports(classifier=classifier, retriever=retriever, generator=generator)
    req = make_request(query="Who won the IPL last year?")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")
    assert generator.stream_calls == 0


async def test_chit_chat_does_not_trigger_the_retrieval_guard() -> None:
    """Greetings must not retrieve: that would be wasted compute on every 'hi'."""
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT))
    retriever = FakeRetriever(chunks=[good_chunk(score=0.9)])
    ports = make_ports(
        classifier=classifier,
        retriever=retriever,
        generator=FakeGenerator(token_batches=[tokens_for("x")], outputs=[good_output()]),
    )
    req = make_request(query="hi")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")
    assert retriever.queries == []
