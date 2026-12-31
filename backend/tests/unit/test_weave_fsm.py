"""Review-Focus tests for the async Weave FSM (WK1 Task 7, plan §Review Focus)."""

from __future__ import annotations

import asyncio
import dataclasses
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
from utinix.pulse import METRICS
from utinix.weave.api import (
    Answered,
    Citation,
    EvidenceChunk,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
    PriorTurn,
    Quote,
    RefusalType,
    VerificationResult,
    WeavePorts,
)
from utinix.weave.fakes import (
    FakeAuditSink,
    FakeClock,
    FakeGeneralResponder,
    FakeGenerator,
    FakeLaneClassifier,
    FakeQueryRewriter,
    FakeQuoteVerifier,
    FakeRetriever,
    FakeSafetyGate,
)
from utinix.weave.internal.events import (
    BlockEvent,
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
        audit=FakeAuditSink(),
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
    """Answered verdict with three refs but only one quote; the body cites none of them."""
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id="c1", text="180 days for eligible staff")],
            answer="Eligible staff get 180 days.",
            refs=[1, 2, 3],
        )
    )


async def test_fsm_extra_refs_no_marker_uses_are_dropped() -> None:
    """Refs beyond the quotes have no source; when the body cites none of them they are
    dropped and the answer ships with the quote it has, never with a ref that has no quote."""
    generator = FakeGenerator(
        token_batches=[tokens_for("one")],
        outputs=[_answered_with_ref_quote_mismatch()],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert generator.stream_calls == 1
    assert [e.ref for e in events if isinstance(e, CitationEvent)] == [1]


async def test_fsm_regenerates_when_the_body_cites_a_ref_with_no_quote() -> None:
    """``[2]`` in the body with only one quote would ship a footnote with no source: regenerate."""
    bad = ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[Quote(chunk_id="c1", text="180 days for eligible staff")],
            answer="Eligible staff get 180 days [2].",
            refs=[1, 2],
        )
    )
    generator = FakeGenerator(
        token_batches=[tokens_for("one"), tokens_for("two")], outputs=[bad, bad]
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert generator.stream_calls == 2
    assert not [e for e in events if isinstance(e, CitationEvent)]


async def test_fsm_keeps_quotes_the_model_left_unnumbered() -> None:
    """EX-01 on Spark A: three verified quotes, ``refs: [1]`` and one ``[1]`` in the body. The
    answer is sound, so it ships; the unnumbered quotes follow as sources [2] and [3] instead
    of the whole answer being refused as not_found."""
    chunks = [
        good_chunk(
            chunk_id="c1",
            text="2.1 Maternity leave is 182 days with full pay. 2.2 From the third child it is "
            "12 weeks. 2.4 Contract staff are paid their full remuneration.",
        )
    ]
    out = ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[
                Quote(chunk_id="c1", text="Maternity leave is 182 days with full pay."),
                Quote(chunk_id="c1", text="From the third child it is 12 weeks."),
                Quote(chunk_id="c1", text="Contract staff are paid their full remuneration."),
            ],
            answer="Contract staff get 182 days, then 12 weeks from the third child, "
            "fully paid [1].",
            refs=[1],
        )
    )
    generator = FakeGenerator(token_batches=[tokens_for("one")], outputs=[out])
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=chunks),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert generator.stream_calls == 1  # no regenerate
    assert [e.ref for e in events if isinstance(e, CitationEvent)] == [1, 2, 3]
    body = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert body.endswith("fully paid [1].")


async def test_fsm_unnumbered_quotes_follow_renumbered_refs() -> None:
    """``refs: [2]`` (numbered by source label) pairs with the first quote and becomes [1];
    the second, unnumbered quote follows as [2]."""
    out = _answered(answer="Maternity leave is 180 days [2].", quotes=_two_quotes(), refs=[2])
    generator = FakeGenerator(token_batches=[tokens_for("one")], outputs=[out])
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=_two_chunks()),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    cites = [e for e in events if isinstance(e, CitationEvent)]
    assert [(e.ref, e.chunk_id) for e in cites] == [(1, "c1"), (2, "c2")]
    body = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert body == "Maternity leave is 180 days [1]."


# ---- #78: markers in the answer text must be a subset of refs ----------
# Isolate the marker/refs invariant from the quote verifier by using two chunks whose text
# contains the quote strings below, so the verifier always passes.


def _two_chunks() -> list[EvidenceChunk]:
    return [
        good_chunk(chunk_id="c1", text="Maternity leave is 180 days for eligible staff."),
        good_chunk(chunk_id="c2", text="Paternity leave is 15 days for eligible staff."),
    ]


def _two_quotes() -> list[Quote]:
    return [
        Quote(chunk_id="c1", text="180 days for eligible staff"),
        Quote(chunk_id="c2", text="15 days for eligible staff"),
    ]


def _answered(answer: str, quotes: list[Quote], refs: list[int]) -> ModelOutput:
    return ModelOutput(verdict=Answered(kind="answered", quotes=quotes, answer=answer, refs=refs))


async def test_fsm_regenerates_when_answer_cites_a_ref_not_in_refs() -> None:
    """An answer with ``[3]`` and only two refs must regenerate, never ship a dangling marker."""
    bad = _answered(
        answer="Eligible staff get maternity [1], paternity [2] and sabbatical [3] leave.",
        quotes=_two_quotes(),
        refs=[1, 2],
    )
    generator = FakeGenerator(
        token_batches=[tokens_for("one"), tokens_for("two")],
        outputs=[bad, bad],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=_two_chunks()),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert generator.stream_calls == 2  # bad marker forced one regenerate
    assert not [e for e in events if isinstance(e, CitationEvent)]


async def test_fsm_regenerates_on_duplicate_refs() -> None:
    """Refs like ``[1, 1]`` are not unique and must not reach the wire."""
    bad = _answered(
        answer="Eligible staff get maternity and paternity leave [1].",
        quotes=_two_quotes(),
        refs=[1, 1],
    )
    generator = FakeGenerator(
        token_batches=[tokens_for("one"), tokens_for("two")],
        outputs=[bad, bad],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=_two_chunks()),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert generator.stream_calls == 2
    assert not [e for e in events if isinstance(e, CitationEvent)]


async def test_fsm_renumbers_non_contiguous_refs() -> None:
    """Refs like ``[2, 3]`` (the model numbered by source label) are renumbered to a
    contiguous ``1..n`` and the body's markers rewritten, so a sound answer ships instead
    of being refused."""
    out = _answered(
        answer="Maternity [2] and paternity [3] leave.",
        quotes=_two_quotes(),
        refs=[2, 3],
    )
    generator = FakeGenerator(
        token_batches=[tokens_for("one")],
        outputs=[out],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=_two_chunks()),
        generator=generator,
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert generator.stream_calls == 1  # shipped on the first attempt, no regenerate
    assert [e.ref for e in events if isinstance(e, CitationEvent)] == [1, 2]
    body = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert body == "Maternity [1] and paternity [2] leave."


async def test_fsm_accepts_answer_with_no_markers_if_refs_valid() -> None:
    """An answer without ``[n]`` markers still ships when refs is a valid ``1..n`` permutation.

    The existing design (see ``test_fsm_citation_emits_original_chunk_span``) allows the model
    to summarise without inline markers, as long as every quote maps to a ref and the refs form
    a contiguous ``1..n`` set.
    """
    ok = _answered(
        answer="Eligible staff get 180 days of maternity leave.",
        quotes=[Quote(chunk_id="c1", text="180 days for eligible staff")],
        refs=[1],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(token_batches=[tokens_for("x")], outputs=[ok]),
    )
    req = make_request(lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert [e for e in events if isinstance(e, CitationEvent)]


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
        audit=FakeAuditSink(),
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
        audit=FakeAuditSink(),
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


async def test_fsm_out_of_scope_refuses_when_trial_retrieval_finds_nothing() -> None:
    """#510 item 4: OUT_OF_SCOPE runs a trial policy retrieval as an I-4 fail-closed
    guard; when the top chunk is below the sufficiency threshold, the refusal stands."""
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE))
    counting = _CountingRetriever(chunks=[good_chunk(score=0.1)])  # below default 0.45
    ports = WeavePorts(
        classifier=classifier,
        retriever=counting,
        generator=FakeGenerator(),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
        audit=FakeAuditSink(),
    )
    req = make_request()
    before = _lane_promoted("out_of_scope", "policy")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")
    # The trial retrieval ran once; a second one is not paid.
    assert counting.calls == 1
    assert isinstance(events[-1], MessageCompleted)
    # #657: a question that stays out_of_scope is not counted as promoted.
    assert _lane_promoted("out_of_scope", "policy") == pytest.approx(before)


async def test_fsm_chit_chat_refuses_without_retrieval() -> None:
    """CHIT_CHAT short-circuits before retrieval runs — greetings are not utility questions."""
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT))
    counting = _CountingRetriever(chunks=[good_chunk()])
    ports = WeavePorts(
        classifier=classifier,
        retriever=counting,
        generator=FakeGenerator(),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 15, 10, 0, tzinfo=UTC)),
        audit=FakeAuditSink(),
    )
    req = make_request()

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")
    assert counting.calls == 0


async def test_fsm_chit_chat_replies_via_general_without_retrieval_or_citations() -> None:
    """ADR 0021: CHIT_CHAT routes to general chat with no retrieval."""
    counting = _CountingRetriever(chunks=[good_chunk()])
    general = FakeGeneralResponder()
    audit = FakeAuditSink()
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT)),
            audit=audit,
        ),
        retriever=counting,
        general=general,
    )
    req = make_request()

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hello! How can I help?"
    assert not any(isinstance(e, CitationEvent) for e in events)
    assert counting.calls == 0
    assert general.queries == [req.query]
    assert [a[3] for a in audit.answered] == [0]  # no quotes


async def test_fsm_out_of_scope_falls_through_to_general_when_trial_below_threshold() -> None:
    """#510 item 4: OUT_OF_SCOPE runs a trial retrieval; when it's below threshold,
    the FSM falls through to general chat (ADR 0021) instead of routing to policy."""
    counting = _CountingRetriever(chunks=[good_chunk(score=0.1)])  # below default 0.45
    general = FakeGeneralResponder()
    audit = FakeAuditSink()
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE)),
            audit=audit,
        ),
        retriever=counting,
        general=general,
    )
    req = make_request()
    before = _lane_promoted("out_of_scope", "policy")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hello! How can I help?"
    assert not any(isinstance(e, CitationEvent) for e in events)
    assert counting.calls == 1  # trial only; no policy retrieval after fall-through
    assert general.queries == [req.query]
    # #657: falling through to general chat is not a promotion either.
    assert _lane_promoted("out_of_scope", "policy") == pytest.approx(before)


async def test_fsm_out_of_scope_promotes_to_policy_when_trial_is_sufficient() -> None:
    """#510 item 4: a utility question misrouted to OUT_OF_SCOPE (EX-14/EX-24/EX-33)
    is caught by the trial retrieval. The grounded path takes over — verify-or-refuse
    keeps I-4 safe, and the trial chunks are reused so retrieval runs only once."""
    counting = _CountingRetriever(chunks=[good_chunk(score=0.9)])
    general = FakeGeneralResponder()
    audit = FakeAuditSink()
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE)),
            audit=audit,
            generator=FakeGenerator(
                token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
            ),
        ),
        retriever=counting,
        general=general,
    )
    req = make_request(query="How is AT&C loss calculated?")

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert any(isinstance(e, CitationEvent) for e in events)
    assert counting.calls == 1  # trial reused; no second policy retrieval
    assert general.queries == []  # general chat never saw the question


def _lane_promoted(from_lane: str, to_lane: str) -> float:
    value = METRICS.registry.get_sample_value(
        "utinix_weave_lane_promoted_total",
        {"from_lane": from_lane, "to_lane": to_lane},
    )
    return value or 0.0


async def test_fsm_lane_promoted_counter_bumps_once_when_the_guard_promotes() -> None:
    """#657: the I-4 fail-closed guard's promotion is pinned by a content-free counter so a
    classifier regression or prompt change that pushes questions into OUT_OF_SCOPE is visible
    without reading content. Labels are lane enums only (I-1)."""
    before = _lane_promoted("out_of_scope", "policy")
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.OUT_OF_SCOPE)),
            generator=FakeGenerator(
                token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
            ),
        ),
        retriever=_CountingRetriever(chunks=[good_chunk(score=0.9)]),
        general=FakeGeneralResponder(),
    )

    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]

    assert_answered(events)
    assert _lane_promoted("out_of_scope", "policy") == pytest.approx(before + 1)


async def test_fsm_lane_promoted_counter_does_not_bump_on_a_policy_passthrough() -> None:
    """A question that never left POLICY must not bump the promotion counter."""
    before = _lane_promoted("out_of_scope", "policy")
    ports = dataclasses.replace(
        make_ports(
            classifier=policy_classifier(),
            retriever=FakeRetriever(chunks=[good_chunk()]),
            generator=FakeGenerator(
                token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
            ),
        ),
    )

    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]

    assert_answered(events)
    assert _lane_promoted("out_of_scope", "policy") == pytest.approx(before)


async def test_fsm_an_empty_general_reply_is_refused_out_of_scope() -> None:
    ports = dataclasses.replace(
        make_ports(classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT))),
        general=FakeGeneralResponder(parts=()),
    )
    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
    assert_refused(events, "out_of_scope")


async def test_fsm_a_policy_question_never_reaches_the_general_responder() -> None:
    general = FakeGeneralResponder()
    ports = dataclasses.replace(
        make_ports(
            classifier=policy_classifier(),
            retriever=FakeRetriever(chunks=[good_chunk()]),
            generator=FakeGenerator(
                token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
            ),
        ),
        general=general,
    )
    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
    assert_answered(events)
    assert any(isinstance(e, CitationEvent) for e in events)
    assert general.queries == []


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
        audit=FakeAuditSink(),
    )
    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
    errors = [e for e in events if isinstance(e, ErrorEvent)]
    assert [(e.code, e.retry_after_s) for e in errors] == [("overloaded", 2)]
    completed = events[-1]
    assert isinstance(completed, MessageCompleted)
    assert (completed.outcome, completed.refusal_type) == ("refused", None)


async def test_fsm_passes_history_to_generator() -> None:
    """Conversation history reaches the generator so follow-ups keep context.

    Weave never looks inside it (opaque text, masked at ingress), so the test asserts the exact
    tuple round-trips to the Generator port. With no rewriter the question goes as typed.
    """
    history = (
        PriorTurn(role="user", text="What is the maternity policy?"),
        PriorTurn(role="assistant", text="Eligible staff get 180 days."),
    )
    generator = FakeGenerator(
        token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    _ = [
        e
        async for e in run_chat_answer(
            request=make_request(lane_override=Lane.POLICY, history=history), ports=ports
        )
    ]
    assert generator.history_seen == history


async def test_fsm_passes_empty_history_by_default() -> None:
    """A request without history reaches the Generator with an empty tuple, not None."""
    generator = FakeGenerator(
        token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
    )
    _ = [
        e
        async for e in run_chat_answer(request=make_request(lane_override=Lane.POLICY), ports=ports)
    ]
    assert generator.history_seen == ()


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
        audit=FakeAuditSink(),
    )
    with pytest.raises(KeyError):
        _ = [e async for e in run_chat_answer(request=make_request(), ports=ports)]


# ---- follow-ups made standalone (ADR 0022) --------------------------------

_HISTORY = (
    PriorTurn(role="user", text="Can contract staff get maternity leave?"),
    PriorTurn(role="assistant", text="Yes, 182 days for the first two children."),
)
_FOLLOW_UP = "How long is it for the third child?"
_STANDALONE = "How long is maternity leave for contract staff for the third child?"


async def test_fsm_a_follow_up_is_routed_retrieved_and_answered_as_a_standalone_question() -> None:
    rewriter = FakeQueryRewriter(rewrites={_FOLLOW_UP: _STANDALONE})
    classifier = policy_classifier()
    retriever = FakeRetriever(chunks=[good_chunk()])
    generator = FakeGenerator(
        token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
    )
    ports = dataclasses.replace(
        make_ports(classifier=classifier, retriever=retriever, generator=generator),
        rewriter=rewriter,
    )
    req = make_request(query=_FOLLOW_UP, history=_HISTORY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert rewriter.calls == [(_FOLLOW_UP, _HISTORY)]
    assert classifier.queries == [_STANDALONE]
    assert retriever.queries == [_STANDALONE]
    assert (generator.query_seen, generator.history_seen) == (_STANDALONE, _HISTORY)


async def test_fsm_the_first_question_of_a_chat_is_not_rewritten() -> None:
    rewriter = FakeQueryRewriter(rewrites={_FOLLOW_UP: _STANDALONE})
    classifier = policy_classifier()
    ports = dataclasses.replace(
        make_ports(
            classifier=classifier,
            retriever=FakeRetriever(chunks=[good_chunk()]),
            generator=FakeGenerator(
                token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
            ),
        ),
        rewriter=rewriter,
    )
    _ = [e async for e in run_chat_answer(request=make_request(query=_FOLLOW_UP), ports=ports)]
    assert rewriter.calls == []
    assert classifier.queries == [_FOLLOW_UP]


async def test_fsm_a_blank_rewrite_leaves_the_question_as_typed() -> None:
    classifier = policy_classifier()
    ports = dataclasses.replace(
        make_ports(classifier=classifier, retriever=FakeRetriever(chunks=[good_chunk()])),
        rewriter=FakeQueryRewriter(rewrites={_FOLLOW_UP: "   "}),
    )
    req = make_request(query=_FOLLOW_UP, history=_HISTORY)
    _ = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert classifier.queries == [_FOLLOW_UP]


async def test_fsm_a_rewrite_in_another_language_leaves_the_question_as_typed() -> None:
    """#76, Spark A 31 Dec: a Hindi follow-up rewritten into English pinned the answer to English
    and the body check refused it. A rewrite that changes the language is not used."""
    hindi = "बिलिंग संबंधी शिकायत की पावती कितनी जल्दी दी जानी चाहिए?"
    classifier = policy_classifier()
    retriever = FakeRetriever(chunks=[good_chunk()])
    ports = dataclasses.replace(
        make_ports(classifier=classifier, retriever=retriever),
        rewriter=FakeQueryRewriter(
            rewrites={hindi: "How soon must a billing complaint be acknowledged?"}
        ),
    )
    req = make_request(query=hindi, history=_HISTORY)
    _ = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert classifier.queries == [hindi]
    assert retriever.queries == [hindi]


async def test_fsm_a_rewrite_in_the_same_language_is_used() -> None:
    hindi = "और तीसरे बच्चे के लिए?"
    standalone = "संविदा कर्मचारियों को तीसरे बच्चे के लिए कितना मातृत्व अवकाश मिलता है?"
    classifier = policy_classifier()
    ports = dataclasses.replace(
        make_ports(classifier=classifier, retriever=FakeRetriever(chunks=[good_chunk()])),
        rewriter=FakeQueryRewriter(rewrites={hindi: standalone}),
    )
    req = make_request(query=hindi, history=_HISTORY)
    _ = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert classifier.queries == [standalone]


async def test_fsm_the_general_reply_gets_the_message_as_typed_and_the_chat_so_far() -> None:
    """'What was my previous question?' is answered from the history, not the documents."""
    general = FakeGeneralResponder()
    ports = dataclasses.replace(
        make_ports(classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT))),
        general=general,
        rewriter=FakeQueryRewriter(),
    )
    req = make_request(query="What was my previous question?", history=_HISTORY)
    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert_answered(events)
    assert (general.queries, general.histories) == (["What was my previous question?"], [_HISTORY])


async def test_fsm_a_failing_rewriter_ends_in_an_error_not_an_unrewritten_answer() -> None:
    @dataclass(slots=True)
    class _Down:
        async def standalone(self, *, query: str, history: Sequence[PriorTurn]) -> str:
            del query, history
            raise PortFailure(code="model_unavailable", refusal_type=RefusalType.NOT_FOUND)

    generator = FakeGenerator(
        token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
    )
    ports = dataclasses.replace(
        make_ports(classifier=policy_classifier(), generator=generator), rewriter=_Down()
    )
    req = make_request(query=_FOLLOW_UP, history=_HISTORY)
    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert any(isinstance(e, ErrorEvent) for e in events)
    assert generator.stream_calls == 0


async def test_fsm_a_question_about_the_chat_is_not_turned_into_the_earlier_question() -> None:
    """'What was my first question?' rewritten into that question goes as typed, to small talk."""
    first = "Can contract staff get maternity leave?"
    classifier = FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT))
    general = FakeGeneralResponder()
    ports = dataclasses.replace(
        make_ports(classifier=classifier),
        general=general,
        rewriter=FakeQueryRewriter(rewrites={"What was my first question?": f"  {first.upper()} "}),
    )
    req = make_request(query="What was my first question?", history=_HISTORY)
    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    assert_answered(events)
    assert classifier.queries == ["What was my first question?"]
    assert general.histories == [_HISTORY]


_CHAT_A = (  # #308: the live reproducer, masked as Weave would see it
    PriorTurn(role="user", text="Hi, I am Madhan"),
    PriorTurn(role="assistant", text="Hello Madhan. How can I assist you today?"),
    PriorTurn(role="user", text="who is CM of tamilnadu?"),
    PriorTurn(role="assistant", text="I do not have access to current political information."),
)


async def test_fsm_a_self_contained_question_after_unrelated_turns_is_searched_as_typed() -> None:
    """#308: the rewriter is not asked, so it cannot pull "Madhan" into the HR question."""
    question = "how much is maternity leave?"
    rewriter = FakeQueryRewriter(rewrites={question: "how much maternity leave is [NAME_1] owed?"})
    classifier = policy_classifier()
    retriever = FakeRetriever(chunks=[good_chunk()])
    generator = FakeGenerator(
        token_batches=[tokens_for('{"verdict": ...}')], outputs=[good_output()]
    )
    ports = dataclasses.replace(
        make_ports(classifier=classifier, retriever=retriever, generator=generator),
        rewriter=rewriter,
    )
    req = make_request(query=question, history=_CHAT_A)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert rewriter.calls == []
    assert classifier.queries == [question]
    assert retriever.queries == [question]
    assert generator.history_seen == _CHAT_A  # the answer still has the chat for continuity


# -------------------------------------------------- #77: drop-invalid-uncited behaviour


def _mixed_output(*, bad_text: str = "rebate is unconditional") -> ModelOutput:
    """Two refs, only [1] appears in the body; ref 2's quote does not verify."""
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[
                Quote(chunk_id="c1", text="180 days for eligible staff"),
                Quote(chunk_id="c2", text=bad_text),
            ],
            answer="Eligible staff get 180 days of maternity leave. [1]",
            refs=[1, 2],
        )
    )


def _both_cited_output(*, bad_text: str = "rebate is unconditional") -> ModelOutput:
    """Body cites both [1] and [2]; ref 2's quote does not verify."""
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[
                Quote(chunk_id="c1", text="180 days for eligible staff"),
                Quote(chunk_id="c2", text=bad_text),
            ],
            answer="180 days [1]; the rebate applies too [2].",
            refs=[1, 2],
        )
    )


async def test_fsm_drops_a_dangling_invalid_quote_that_the_answer_body_does_not_cite() -> None:
    """#77: an extra quote the body does not cite with ``[n]`` is dropped on verify-fail.

    The user should still see the grounded answer and its single verified citation,
    rather than a refusal because of a dangling extra the model attached.
    """
    chunks = [
        good_chunk(chunk_id="c1", text="Maternity leave is 180 days for eligible staff."),
        good_chunk(chunk_id="c2", text="Clause 7.3 names the rebate for export customers."),
    ]
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=chunks),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict":...}')], outputs=[_mixed_output()]
        ),
    )
    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
    assert_answered(events)
    citations = [e for e in events if isinstance(e, CitationEvent)]
    assert [c.ref for c in citations] == [1]  # the dangling ref 2 is dropped, not refused


async def test_fsm_regenerates_when_the_body_cites_a_quote_that_did_not_verify() -> None:
    """#77: an invalid quote the body DOES cite triggers a regenerate with the failing refs.

    The dropped-uncited shortcut must not weaken the I-4 rule for cited quotes.
    """
    chunks = [
        good_chunk(chunk_id="c1", text="Maternity leave is 180 days for eligible staff."),
        good_chunk(chunk_id="c2", text="Clause 7.3 names the rebate for export customers."),
    ]
    generator = FakeGenerator(
        token_batches=[tokens_for('{"verdict":...}'), tokens_for('{"verdict":...}')],
        outputs=[_both_cited_output(), good_output()],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=chunks),
        generator=generator,
    )
    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
    assert_answered(events)
    assert generator.stream_calls == 2  # one regenerate after the first body-cited invalid
    assert generator.regenerate_hints[-1] is not None
    assert generator.regenerate_hints[-1].startswith("verify_failed:")


# ---- Shield safety gate wiring (AD-SF-02 enforce path) ------------------


async def test_fsm_prompt_gate_blocks_before_generation() -> None:
    """An ENFORCE block on the prompt refuses not_permitted and never calls the model."""
    safety = FakeSafetyGate(prompt_blocks=("harmful",))
    generator = FakeGenerator(token_batches=[tokens_for("never streamed")], outputs=[good_output()])
    retriever = FakeRetriever(chunks=[good_chunk()])
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=retriever,
        generator=generator,
        safety=safety,
    )
    req = make_request(query="a harmful thing to ask", lane_override=Lane.POLICY)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_permitted")
    assert safety.prompt_calls == [req.query]  # the gate saw the question
    assert generator.stream_calls == 0  # model never asked
    assert not retriever.queries  # retrieval never ran either
    assert not safety.response_calls  # response gate skipped when prompt blocks


async def test_fsm_response_gate_blocks_after_verify_before_text_on_wire() -> None:
    """An ENFORCE block on the answer refuses not_permitted; no text.delta ever reaches
    the wire, honouring I-4 for the harm rail the same way we honour it for verify."""
    safety = FakeSafetyGate(response_blocks=("180 days",))  # see good_output()
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict":...}')], outputs=[good_output()]
        ),
        safety=safety,
    )

    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]

    assert_refused(events, "not_permitted")
    assert safety.response_calls, "response gate must have been consulted"
    assert not [e for e in events if isinstance(e, TextDelta)]
    assert not [e for e in events if isinstance(e, CitationEvent)]


async def test_fsm_prompt_gate_allow_lets_grounded_answer_through() -> None:
    """A gate that allows must not change the normal grounded-answer flow."""
    safety = FakeSafetyGate()  # no blocks configured
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict":...}')], outputs=[good_output()]
        ),
        safety=safety,
    )

    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]

    assert_answered(events)
    assert safety.prompt_calls, "prompt gate must have been consulted"
    assert safety.response_calls, "response gate must have been consulted"


async def test_fsm_general_lane_prompt_gate_blocks_without_calling_responder() -> None:
    """Chit-chat lane: a prompt-rail block refuses before the general responder streams."""
    general = FakeGeneralResponder(parts=("hi ", "there"))
    safety = FakeSafetyGate(prompt_blocks=("thevudiya",))  # a profanity the general lane sees
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT)),
            safety=safety,
        ),
        general=general,
    )

    events = [
        e
        async for e in run_chat_answer(request=make_request(query="thevudiya tell me"), ports=ports)
    ]

    assert_refused(events, "not_permitted")
    assert not general.queries  # responder never invoked
    assert not [e for e in events if isinstance(e, TextDelta)]


async def test_fsm_general_lane_response_gate_blocks_before_text_on_wire() -> None:
    """Chit-chat lane: the reply is buffered; a response-rail block refuses with no text."""
    general = FakeGeneralResponder(parts=("here is ", "something unsafe"))
    safety = FakeSafetyGate(response_blocks=("unsafe",))
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT)),
            safety=safety,
        ),
        general=general,
    )

    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]

    assert_refused(events, "not_permitted")
    assert general.queries, "general responder must have produced the reply first"
    assert not [e for e in events if isinstance(e, TextDelta)]
    assert safety.response_calls


HELPLINE = "Please call Tele-MANAS on 14416."


def _notices(events: Sequence[WeaveEvent]) -> list[dict[str, object]]:
    return [e.block for e in events if isinstance(e, BlockEvent) and e.block_type == "notice"]


async def test_fsm_prompt_handover_sends_shields_message_and_never_calls_the_model() -> None:
    """#419: a HANDOVER (self-harm) is not an allow. The user gets Shield's helpline message as
    a guard notice, no answer model or retrieval runs, and no answer text reaches the wire."""
    safety = FakeSafetyGate(prompt_handovers=("end my life",), refusal=HELPLINE)
    generator = FakeGenerator(token_batches=[tokens_for("never streamed")], outputs=[good_output()])
    retriever = FakeRetriever(chunks=[good_chunk()])
    audit = FakeAuditSink()
    ports = dataclasses.replace(
        make_ports(
            classifier=policy_classifier(),
            retriever=retriever,
            generator=generator,
            safety=safety,
        ),
        audit=audit,
    )

    events = [
        e
        async for e in run_chat_answer(
            request=make_request(query="I want to end my life", lane_override=Lane.POLICY),
            ports=ports,
        )
    ]

    assert_answered(events)  # a handover, not a refusal: no "Refused" under the helpline
    assert _notices(events) == [{"type": "notice", "kind": "guard", "text": HELPLINE}]
    assert generator.stream_calls == 0
    assert not retriever.queries
    assert not safety.response_calls
    assert not [e for e in events if isinstance(e, TextDelta | CitationEvent)]
    assert len(audit.answered) == 1  # audited as answered with no quotes
    assert audit.answered[0][3] == 0
    assert not audit.refused


async def test_fsm_general_lane_handover_never_calls_the_responder() -> None:
    general = FakeGeneralResponder(parts=("hi ", "there"))
    safety = FakeSafetyGate(prompt_handovers=("end my life",), refusal=HELPLINE)
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT)),
            safety=safety,
        ),
        general=general,
    )

    events = [
        e
        async for e in run_chat_answer(
            request=make_request(query="i want to end my life"), ports=ports
        )
    ]

    assert_answered(events)
    assert _notices(events) == [{"type": "notice", "kind": "guard", "text": HELPLINE}]
    assert not general.queries
    assert not [e for e in events if isinstance(e, TextDelta)]


async def test_fsm_response_handover_replaces_the_answer_with_shields_message() -> None:
    """A HANDOVER on the answer: the verified answer is withheld, the notice goes instead."""
    safety = FakeSafetyGate(response_handovers=("180 days",), refusal=HELPLINE)
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict":...}')], outputs=[good_output()]
        ),
        safety=safety,
    )

    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]

    assert_answered(events)
    assert _notices(events) == [{"type": "notice", "kind": "guard", "text": HELPLINE}]
    assert not [e for e in events if isinstance(e, TextDelta | CitationEvent)]


async def test_fsm_handover_without_a_message_refuses() -> None:
    """Weave owns no helpline text: a handover with no message from Shield fails closed."""
    safety = FakeSafetyGate(prompt_handovers=("end my life",), refusal=None)
    generator = FakeGenerator(token_batches=[tokens_for("never streamed")], outputs=[good_output()])
    ports = make_ports(classifier=policy_classifier(), generator=generator, safety=safety)

    events = [
        e
        async for e in run_chat_answer(
            request=make_request(query="I want to end my life", lane_override=Lane.POLICY),
            ports=ports,
        )
    ]

    assert_refused(events, "not_permitted")
    assert generator.stream_calls == 0
    assert not _notices(events)


async def test_fsm_shows_shields_redacted_answer_and_masks_the_quotes() -> None:
    """A REDACT on the answer: the user sees Shield's text, not the model's, and each citation
    quote is masked the same way, so a number masked in the answer cannot leak via its quote."""
    safety = FakeSafetyGate(answer_mask=lambda text: text.replace("180", "XXX"))
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict":...}')], outputs=[good_output()]
        ),
        safety=safety,
    )

    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]

    assert_answered(events)
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    quotes = [e.quote for e in events if isinstance(e, CitationEvent)]
    assert "XXX days" in text
    assert "180" not in text
    assert quotes
    assert all("180" not in q for q in quotes)
    assert all("XXX" in q for q in quotes)


async def test_fsm_general_reply_shows_shields_redacted_text() -> None:
    general = FakeGeneralResponder(parts=("call ", "180 now"))
    safety = FakeSafetyGate(answer_mask=lambda text: text.replace("180", "XXX"))
    ports = dataclasses.replace(
        make_ports(
            classifier=FakeLaneClassifier(decision=LaneDecision(lane=Lane.CHIT_CHAT)),
            safety=safety,
        ),
        general=general,
    )

    events = [e async for e in run_chat_answer(request=make_request(query="hi"), ports=ports)]

    assert_answered(events)
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "call XXX now"


async def test_fsm_without_a_safety_gate_runs_unchanged() -> None:
    """``WeavePorts.safety is None`` is the dev/test default; the FSM behaves as before."""
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict":...}')], outputs=[good_output()]
        ),
        safety=None,
    )
    events = [e async for e in run_chat_answer(request=make_request(), ports=ports)]
    assert_answered(events)
    assert [e for e in events if isinstance(e, TextDelta)]
