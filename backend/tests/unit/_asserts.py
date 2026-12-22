"""Shared assertions for Weave FSM event-stream tests."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from utinix.weave.api import (
    Answered,
    ChatAnswerRequest,
    EvidenceChunk,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
    PriorTurn,
    Quote,
    Refused,
    WeavePorts,
)
from utinix.weave.fakes import (
    FakeAuditSink,
    FakeClock,
    FakeGenerator,
    FakeLaneClassifier,
    FakeQuoteVerifier,
    FakeRetriever,
    FakeSafetyGate,
)
from utinix.weave.internal.events import MessageCompleted, WeaveEvent


def assert_answered(events: Sequence[WeaveEvent]) -> MessageCompleted:
    """Return the final MessageCompleted event and assert answered outcome."""
    assert len(events) >= 2, f"expected started+completed; got {len(events)}"
    completed = events[-1]
    assert isinstance(completed, MessageCompleted), (
        f"not MessageCompleted: {type(completed).__name__}"
    )
    assert completed.outcome == "answered", f"outcome={completed.outcome}"
    assert completed.refusal_type is None
    return completed


def assert_refused(
    events: Sequence[WeaveEvent],
    refusal_type: Literal["not_found", "not_permitted", "out_of_scope"],
) -> MessageCompleted:
    """Return the final MessageCompleted event and assert refused with the given type."""
    assert len(events) >= 2, f"expected started+completed; got {len(events)}"
    completed = events[-1]
    assert isinstance(completed, MessageCompleted), (
        f"not MessageCompleted: {type(completed).__name__}"
    )
    assert completed.outcome == "refused", f"outcome={completed.outcome}"
    assert completed.refusal_type == refusal_type, (
        f"refusal_type={completed.refusal_type} want {refusal_type}"
    )
    return completed


def make_request(  # noqa: PLR0913 - test builder; every field maps to a ChatAnswerRequest arg
    *,
    query: str = "What is maternity leave?",
    lane_override: Lane | None = None,
    as_of_override: str | None = None,
    sufficiency_threshold: float = 0.45,
    message_id: UUID | None = None,
    chat_id: UUID | None = None,
    actor_hmac: str = "",
    history: tuple[PriorTurn, ...] = (),
) -> ChatAnswerRequest:
    return ChatAnswerRequest(
        message_id=message_id or uuid4(),
        chat_id=chat_id or uuid4(),
        thread_id=uuid4(),
        query=query,
        lane_override=lane_override,
        as_of_override=as_of_override,
        sufficiency_threshold=sufficiency_threshold,
        actor_hmac=actor_hmac,
        history=history,
    )


def make_ports(  # noqa: PLR0913 - test builder; one kw per Weave port
    *,
    classifier: FakeLaneClassifier | None = None,
    retriever: FakeRetriever | None = None,
    generator: FakeGenerator | None = None,
    verifier: FakeQuoteVerifier | None = None,
    clock: FakeClock | None = None,
    audit: FakeAuditSink | None = None,
    safety: FakeSafetyGate | None = None,
) -> WeavePorts:
    return WeavePorts(
        classifier=classifier or FakeLaneClassifier(),
        retriever=retriever or FakeRetriever(),
        generator=generator or FakeGenerator(),
        verifier=verifier or FakeQuoteVerifier(),
        clock=clock or FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
        audit=audit or FakeAuditSink(),
        safety=safety,
    )


def good_chunk(
    *,
    chunk_id: str = "c1",
    text: str = "Maternity leave is 180 days for eligible staff.",
    score: float | None = 0.9,
) -> EvidenceChunk:
    return EvidenceChunk(
        chunk_id=chunk_id,
        text=text,
        document_version_id="doc-v1",
        clause_id="clause-1",
        title="Maternity Leave Policy",
        doc_id="doc-maternity",
        page=1,
        score=score,
    )


def good_output(*, chunk_id: str = "c1", ref: int = 1) -> ModelOutput:
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id=chunk_id, text="180 days for eligible staff")],
            answer="Eligible staff get 180 days of maternity leave.",
            refs=[ref],
        )
    )


def bad_output() -> ModelOutput:
    """An ``Answered`` whose quote is NOT present in any chunk (verify will fail)."""
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id="c1", text="90 days of banana leave")],
            answer="Eligible staff get 90 days.",
            refs=[1],
        )
    )


def refused_output(
    refusal_type: Literal["not_found", "not_permitted", "out_of_scope"] = "not_found",
) -> ModelOutput:
    return ModelOutput(
        verdict=Refused(kind="refused", refusal_type=refusal_type, reason="test"),
    )


def tokens_for(answer: str) -> list[GenToken]:
    """Emit a text token stream followed by a done token.

    The FSM ignores the exact byte sequence and only acts on the parsed
    output, so one text chunk is enough for most tests. Pass multiple by
    splitting the string beforehand.
    """
    return [GenToken(kind="text", delta=answer), GenToken(kind="done")]


def policy_classifier(as_of: str | None = None) -> FakeLaneClassifier:
    return FakeLaneClassifier(decision=LaneDecision(lane=Lane.POLICY, as_of=as_of))
