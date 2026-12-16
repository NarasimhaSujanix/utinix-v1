"""Unit tests for the POL-KN-04 sufficiency gate (default threshold 0.45)."""

from __future__ import annotations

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
from utinix.weave.api import Lane
from utinix.weave.fakes import FakeGenerator, FakeRetriever
from utinix.weave.internal.fsm import DEFAULT_SUFFICIENCY_THRESHOLD, run_chat_answer


def test_default_threshold_matches_policy() -> None:
    assert DEFAULT_SUFFICIENCY_THRESHOLD == 0.45


async def test_sufficiency_refuses_below_threshold_without_generating() -> None:
    generator = FakeGenerator(token_batches=[tokens_for("x")], outputs=[good_output()])
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk(score=0.3)]),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert generator.stream_calls == 0


async def test_sufficiency_answers_at_threshold() -> None:
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk(score=0.45)]),
        generator=FakeGenerator(
            token_batches=[tokens_for("ok")],
            outputs=[good_output()],
        ),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert_answered(events)


async def test_sufficiency_uses_max_score_across_chunks() -> None:
    chunks = [
        good_chunk(chunk_id="c0", text="Unrelated text.", score=0.1),
        good_chunk(score=0.9),
    ]
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=chunks),
        generator=FakeGenerator(
            token_batches=[tokens_for("ok")],
            outputs=[good_output()],
        ),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert_answered(events)


async def test_sufficiency_configurable_threshold() -> None:
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk(score=0.3)]),
        generator=FakeGenerator(
            token_batches=[tokens_for("ok")],
            outputs=[good_output()],
        ),
    )
    req = make_request(lane_override=Lane.POLICY, sufficiency_threshold=0.2)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert_answered(events)
