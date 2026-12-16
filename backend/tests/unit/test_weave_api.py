"""Public surface tests for the Weave answer engine (WK1 Task 8)."""

from __future__ import annotations

import pytest

from tests.unit._asserts import (
    good_chunk,
    good_output,
    make_ports,
    make_request,
    policy_classifier,
    tokens_for,
)
from utinix.weave import (
    Lane,
    MessageCompleted,
    MessageStarted,
    run_chat_answer,
)
from utinix.weave.fakes import FakeGenerator, FakeRetriever


async def test_run_chat_answer_is_exported_from_package_root() -> None:
    """Consumers import run_chat_answer + ChatAnswerRequest + WeavePorts from utinix.weave."""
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

    assert isinstance(events[0], MessageStarted)
    assert isinstance(events[-1], MessageCompleted)
    assert events[-1].outcome == "answered"


async def test_run_chat_answer_rejects_non_weaveports() -> None:
    req = make_request()
    with pytest.raises(TypeError, match="WeavePorts"):
        async for _ in run_chat_answer(request=req, ports=object()):
            pass


def test_chat_answer_request_is_frozen() -> None:
    req = make_request()
    with pytest.raises(AttributeError):
        req.query = "mutate"  # type: ignore[misc]


def test_weave_ports_is_frozen() -> None:
    ports = make_ports()
    with pytest.raises(AttributeError):
        ports.clock = None  # type: ignore[misc]


def test_public_names_exported() -> None:
    from utinix import weave  # noqa: PLC0415

    expected = {
        "run_chat_answer",
        "ChatAnswerRequest",
        "WeavePorts",
        "WeaveEvent",
        "MessageStarted",
        "MessageCompleted",
        "MessageStopped",
        "TextDelta",
        "CitationEvent",
        "Lane",
        "LaneDecision",
        "RefusalType",
        "EvidenceChunk",
        "Citation",
        "VerificationResult",
        "verify_citations",
        "Clock",
    }
    missing = expected - set(dir(weave))
    assert not missing, f"missing exports: {missing}"
