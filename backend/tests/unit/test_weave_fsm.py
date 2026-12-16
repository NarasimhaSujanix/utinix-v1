"""Review-Focus tests for the async Weave FSM (WK1 Task 7, plan §Review Focus)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import cast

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
from utinix.weave.api import (
    Answered,
    Citation,
    EvidenceChunk,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
    Quote,
    VerificationResult,
    WeavePorts,
)
from utinix.weave.fakes import (
    FakeClock,
    FakeGenerator,
    FakeLaneClassifier,
    FakeQuoteVerifier,
    FakeRetriever,
)
from utinix.weave.internal.events import (
    CitationEvent,
    ErrorEvent,
    MessageCompleted,
    TextDelta,
    WeaveEvent,
)
from utinix.weave.internal.fsm import PortFailure, run_chat_answer

pytestmark = pytest.mark.asyncio


# ---- invariant I-4: text is never on the wire before verify -------------


async def test_fsm_no_text_delta_before_verify() -> None:
    """``text.delta`` and ``citation`` must sit AFTER verify, not during stream."""
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict": ...}')],
            outputs=[good_output()],
        ),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    text_indices = [i for i, e in enumerate(events) if isinstance(e, TextDelta)]
    citation_indices = [i for i, e in enumerate(events) if isinstance(e, CitationEvent)]
    completed_idx = next(i for i, e in enumerate(events) if isinstance(e, MessageCompleted))
    assert text_indices, "text.delta must be emitted"
    assert text_indices[0] > 0, "text.delta must sit after message.started"
    assert all(i < completed_idx for i in text_indices + citation_indices)
    # text.delta contains the parsed answer, not the raw buffer (which was JSON-shaped).
    joined_text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert joined_text == "Eligible staff get 180 days of maternity leave."


async def test_fsm_no_text_emitted_on_failed_attempt() -> None:
    """A failed verify attempt produces no text.delta and no citation."""
    generator = FakeGenerator(
        token_batches=[tokens_for("attempt one"), tokens_for("attempt two")],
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
    assert not [e for e in events if isinstance(e, TextDelta)]
    assert not [e for e in events if isinstance(e, CitationEvent)]


# ---- cancellation: re-raise without yielding ---------------------------


async def test_fsm_cancel_reraises_without_yielding() -> None:
    """``athrow(CancelledError)`` must re-raise; no stopped event comes from the FSM."""
    tokens: list[GenToken] = [GenToken(kind="text", delta=f"t{i}") for i in range(50)]
    tokens.append(GenToken(kind="done"))

    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(token_batches=[tokens], outputs=[good_output()]),
    )
    req = make_request(lane_override=Lane.POLICY)

    agen = cast(
        "AsyncGenerator[WeaveEvent]",
        run_chat_answer(request=req, ports=ports),
    )
    # Drain at least the started event so the generator is suspended inside its body.
    _ = await agen.__anext__()

    with pytest.raises(asyncio.CancelledError):
        await agen.athrow(asyncio.CancelledError)


# ---- port failure: error + completed{refused} --------------------------


@dataclass(slots=True)
class _FailingRetriever:
    async def retrieve(  # noqa: PLR0913 - matches Retriever port signature
        self,
        *,
        query: str,
        lane: Lane,
        user_hash: bytes,
        groups: frozenset[str],
        collections: frozenset[str],
        as_of: str | None = None,
        limit: int = 20,
    ) -> Sequence[EvidenceChunk]:
        del query, lane, as_of, user_hash, groups, collections, limit
        from utinix.weave.api import RefusalType  # noqa: PLC0415

        raise PortFailure(
            code="retriever_unavailable",
            refusal_type=RefusalType.NOT_FOUND,
            retry_after_s=3,
        )


async def test_fsm_port_failure_emits_error_then_completed_refused() -> None:
    """A port that raises PortFailure gets one error event + completed{refused}."""
    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=_FailingRetriever(),
        generator=FakeGenerator(),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    errors = [e for e in events if isinstance(e, ErrorEvent)]
    assert len(errors) == 1
    assert errors[0].code == "retriever_unavailable"
    assert errors[0].retry_after_s == 3
    assert_refused(events, "not_found")


# ---- refs/quotes length mismatch: fail verify, not silent drop ----------


def _answered_with_ref_quote_mismatch() -> ModelOutput:
    """Answered verdict with three refs but only one quote."""
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id="c1", text="180 days for eligible staff")],
            answer="Eligible staff get 180 days.",
            refs=[1, 2, 3],
        )
    )


async def test_fsm_refs_quotes_mismatch_counts_as_verify_fail() -> None:
    """Extra refs with no quote must regenerate, not ship with unverified refs."""
    generator = FakeGenerator(
        token_batches=[tokens_for("one"), tokens_for("two")],
        outputs=[_answered_with_ref_quote_mismatch(), _answered_with_ref_quote_mismatch()],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert generator.stream_calls == 2  # the mismatch forced a regenerate
    assert not [e for e in events if isinstance(e, CitationEvent)]


# ---- sufficiency gate: fail-closed when any chunk has no score ----------


async def test_fsm_sufficiency_fail_closed_on_missing_score() -> None:
    """``score=None`` on any chunk refuses before generation (fail-closed)."""
    chunks = [good_chunk(chunk_id="c1", score=None)]
    generator = FakeGenerator(token_batches=[tokens_for("x")], outputs=[good_output()])
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=chunks),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert generator.stream_calls == 0


# ---- citations: emit the original chunk span, not the normalised quote --


async def test_fsm_citation_emits_original_chunk_span() -> None:
    """``citation.quote`` is the substring of ``chunk.text`` that matched."""
    nbsp_chunk = good_chunk(text="Maternity leave is 180 days.")
    # The model's quote uses regular spaces; the verifier passes via NFC
    # fold; the emitted citation carries the NBSP-bearing original.
    quote_model_sent = "180 days"

    @dataclass(slots=True)
    class _StaticVerifier:
        async def verify(
            self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
        ) -> VerificationResult:
            del citations, evidence
            return VerificationResult(ok=True)

    class _SingleQuote:
        def __init__(self, quote: str) -> None:
            self._quote = quote

        def __call__(self) -> ModelOutput:
            return ModelOutput(
                verdict=Answered(
                    kind="answered",
                    quotes=[Quote(chunk_id="c1", text=self._quote)],
                    answer="Answer.",
                    refs=[1],
                )
            )

    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[nbsp_chunk]),
        generator=FakeGenerator(
            token_batches=[tokens_for("x")], outputs=[_SingleQuote(quote_model_sent)()]
        ),
        verifier=_StaticVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    citations = [e for e in events if isinstance(e, CitationEvent)]
    assert len(citations) == 1
    # NBSP survives in the emitted span (direct substring of chunk.text).
    assert " " in citations[0].quote


# ---- regenerate-then-answer and seq monotonicity ------------------------


async def test_fsm_regenerate_then_answer() -> None:
    """First output fails verify, second succeeds; exactly one citation emitted."""
    generator = FakeGenerator(
        token_batches=[tokens_for("first"), tokens_for("second")],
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
    citations = [e for e in events if isinstance(e, CitationEvent)]
    assert len(citations) == 1
    assert citations[0].ref == 1


def _no_chunks() -> list[EvidenceChunk]:
    return []


@dataclass(slots=True)
class _YieldingRetriever:
    chunks: list[EvidenceChunk] = field(default_factory=_no_chunks)

    async def retrieve(  # noqa: PLR0913 - matches Retriever port signature
        self,
        *,
        query: str,
        lane: Lane,
        user_hash: bytes,
        groups: frozenset[str],
        collections: frozenset[str],
        as_of: str | None = None,
        limit: int = 20,
    ) -> Sequence[EvidenceChunk]:
        del query, lane, as_of, user_hash, groups, collections, limit
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return list(self.chunks)


async def test_fsm_seq_monotonic_through_overlap() -> None:
    """``seq`` must be strictly increasing across every event, even under overlap."""
    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=_YieldingRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(token_batches=[tokens_for("abc")], outputs=[good_output()]),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    seqs = [e.seq for e in events]
    assert seqs == sorted(seqs)
    assert len(seqs) == len(set(seqs))


@dataclass(slots=True)
class _CountingRetriever:
    chunks: list[EvidenceChunk] = field(default_factory=_no_chunks)
    calls: int = 0

    async def retrieve(  # noqa: PLR0913 - matches Retriever port signature
        self,
        *,
        query: str,
        lane: Lane,
        user_hash: bytes,
        groups: frozenset[str],
        collections: frozenset[str],
        as_of: str | None = None,
        limit: int = 20,
    ) -> Sequence[EvidenceChunk]:
        del query, lane, as_of, user_hash, groups, collections, limit
        self.calls += 1
        return list(self.chunks)


async def test_fsm_out_of_scope_refuses_without_retrieval() -> None:
    """``Lane.OUT_OF_SCOPE`` short-circuits before retrieval runs."""
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE))
    counting = _CountingRetriever(chunks=[good_chunk()])
    ports = WeavePorts(
        classifier=classifier,
        retriever=counting,
        generator=FakeGenerator(),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
    )
    req = make_request()

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")
    assert counting.calls == 0
    assert isinstance(events[-1], MessageCompleted)


# ---- gateway errors cross the wall by shape (ADR 0012) -------------------


class _Overloaded(Exception):
    """Shaped like Conduit's GatewayError; Weave never imports Conduit."""

    code = "overloaded"

    def __init__(self) -> None:
        super().__init__("overloaded")
        self.retry_after_s: int | None = 2

    def sse_error(self) -> dict[str, object]:
        return {"type": "error", "code": self.code, "retry_after_s": self.retry_after_s}


@dataclass(slots=True)
class _OverloadedGenerator:
    def stream(self, **_: object) -> AsyncGenerator[GenToken]:
        raise _Overloaded

    async def parse(self, buffer: str) -> ModelOutput:
        raise AssertionError(buffer)


async def test_fsm_gateway_failure_becomes_error_event() -> None:
    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=cast("FakeGenerator", _OverloadedGenerator()),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
    )
    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
    errors = [e for e in events if isinstance(e, ErrorEvent)]
    assert [(e.code, e.retry_after_s) for e in errors] == [("overloaded", 2)]
    completed = events[-1]
    assert isinstance(completed, MessageCompleted)
    assert (completed.outcome, completed.refusal_type) == ("refused", None)


async def test_fsm_other_errors_are_reraised() -> None:
    @dataclass(slots=True)
    class _Broken:
        def stream(self, **_: object) -> AsyncGenerator[GenToken]:
            raise KeyError("bug")

        async def parse(self, buffer: str) -> ModelOutput:
            raise AssertionError(buffer)

    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=cast("FakeGenerator", _Broken()),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
    )
    with pytest.raises(KeyError):
        _ = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
