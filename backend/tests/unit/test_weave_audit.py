"""Audit-emission tests for the Weave FSM (G1 — CERT-In I-11, 180-day log retention).

The FSM calls three ``AuditSink`` entry points, one per state transition:
``record_started`` as the run begins, then exactly one of
``record_answered`` / ``record_refused`` at the terminal state. These tests
pin the exact kwargs each outcome produces so the composition root's
``VaultAuditSink`` can assume the shape at the adapter boundary.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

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
from utinix.weave.api import EvidenceChunk, Lane, RefusalType, WeavePorts
from utinix.weave.fakes import (
    FakeAuditSink,
    FakeClock,
    FakeGenerator,
    FakeQuoteVerifier,
    FakeRetriever,
)
from utinix.weave.internal.fsm import run_chat_answer
from utinix.weave.ports import PortFailure

pytestmark = pytest.mark.asyncio


_ACTOR = "test-actor-hmac_01234567890"  # 16+ URL-safe chars, matches AuditEvent's regex.


async def test_audit_record_started_once_before_answer_path() -> None:
    audit = FakeAuditSink()
    chat_id = uuid4()
    message_id = uuid4()
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict": ...}')],
            outputs=[good_output()],
        ),
        audit=audit,
    )
    req = make_request(
        lane_override=Lane.POLICY,
        chat_id=chat_id,
        message_id=message_id,
        actor_hmac=_ACTOR,
    )

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_answered(events)
    assert audit.started == [(chat_id, message_id, _ACTOR)]


async def test_audit_answered_row_has_quote_count_and_output_tokens() -> None:
    audit = FakeAuditSink()
    chat_id = uuid4()
    message_id = uuid4()
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=FakeGenerator(
            token_batches=[tokens_for('{"verdict": ...}')],
            outputs=[good_output()],
        ),
        audit=audit,
    )
    req = make_request(
        lane_override=Lane.POLICY,
        chat_id=chat_id,
        message_id=message_id,
        actor_hmac=_ACTOR,
    )

    events = [e async for e in run_chat_answer(request=req, ports=ports)]
    completed = assert_answered(events)

    assert len(audit.answered) == 1
    row = audit.answered[0]
    assert row[0] == chat_id
    assert row[1] == message_id
    assert row[2] == _ACTOR
    assert row[3] == 1  # one citation / quote
    # Fake ports report no usage, so the totals are absent and the audit row carries 0 (#80):
    # the row and the completed event stay in lockstep.
    assert completed.usage is None
    assert row[4] == 0
    assert audit.refused == []


async def test_audit_out_of_scope_refusal_records_once() -> None:
    audit = FakeAuditSink()
    chat_id = uuid4()
    message_id = uuid4()
    ports = make_ports(audit=audit)
    req = make_request(
        lane_override=Lane.OUT_OF_SCOPE,
        chat_id=chat_id,
        message_id=message_id,
        actor_hmac=_ACTOR,
    )

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "out_of_scope")
    assert audit.refused == [(chat_id, message_id, _ACTOR, RefusalType.OUT_OF_SCOPE)]
    assert audit.answered == []


async def test_audit_empty_evidence_records_not_found() -> None:
    audit = FakeAuditSink()
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[]),
        audit=audit,
    )
    req = make_request(lane_override=Lane.POLICY, actor_hmac=_ACTOR)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert len(audit.refused) == 1
    assert audit.refused[0][3] == RefusalType.NOT_FOUND
    assert audit.answered == []


async def test_audit_insufficient_score_records_not_found() -> None:
    audit = FakeAuditSink()
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk(score=0.1)]),
        audit=audit,
    )
    req = make_request(lane_override=Lane.POLICY, actor_hmac=_ACTOR)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert len(audit.refused) == 1
    assert audit.refused[0][3] == RefusalType.NOT_FOUND


async def test_audit_two_verify_fails_record_single_refusal() -> None:
    """Both attempts fail — one started row, one refused row, zero answered."""
    audit = FakeAuditSink()
    generator = FakeGenerator(
        token_batches=[tokens_for("one"), tokens_for("two")],
        outputs=[bad_output(), bad_output()],
    )
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=generator,
        audit=audit,
    )
    req = make_request(lane_override=Lane.POLICY, actor_hmac=_ACTOR)

    events = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert_refused(events, "not_found")
    assert len(audit.started) == 1
    assert len(audit.refused) == 1
    assert audit.refused[0][3] == RefusalType.NOT_FOUND
    assert audit.answered == []


# #561: a run that ends without answered or refused writes one ``chat.answer.failed``
# row so Pulse's trace lookup can tell a failure from a run still in flight.


class _FailingGenerator:
    """Model port that raises a ``GatewayFailure`` on the first streamed token."""

    def __init__(self, *, code: str = "model_unavailable") -> None:
        self._code = code

    def stream(self, **_: Any) -> AsyncIterator[Any]:
        code = self._code

        async def _gen() -> AsyncIterator[Any]:
            raise _FakeGatewayError(code=code)
            yield  # pragma: no cover - makes _gen an async generator

        return _gen()

    async def parse(self, buffer: str) -> Any:
        del buffer
        raise _FakeGatewayError(code=self._code)


class _FakeGatewayError(Exception):
    """Lookalike for ``conduit.ports.GatewayFailure``; FSM recognises by shape."""

    def __init__(self, *, code: str) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after_s: int | None = None

    def sse_error(self) -> dict[str, object]:
        return {"code": self.code, "retry_after_s": self.retry_after_s}


class _RaisingRetriever:
    """Retriever that raises an untyped ``PortFailure`` (no refusal_type) so
    the FSM hits the gateway-shaped branch: error event, no refusal row, and
    (after #561) one ``failed`` row keyed by the failure code."""

    async def retrieve(  # noqa: PLR0913 - mirrors the RetrievalPort signature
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
        raise PortFailure(code="retriever_unavailable", refusal_type=None, retry_after_s=2)


async def test_audit_gateway_failure_records_failed_once() -> None:
    """Conduit gateway down: no refused row, one ``failed`` row with the code."""
    audit = FakeAuditSink()
    chat_id = uuid4()
    message_id = uuid4()
    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk()]),
        generator=_FailingGenerator(code="model_overloaded"),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 29, 10, 0, tzinfo=UTC)),
        audit=audit,
    )
    req = make_request(
        lane_override=Lane.POLICY,
        chat_id=chat_id,
        message_id=message_id,
        actor_hmac=_ACTOR,
    )

    _ = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert len(audit.started) == 1
    assert audit.answered == []
    assert audit.refused == []
    assert audit.failed == [(chat_id, message_id, _ACTOR, "model_overloaded")]


async def test_audit_untyped_port_failure_records_failed_not_refused() -> None:
    """A ``PortFailure`` with ``refusal_type=None`` goes to ``failed``, not ``refused``."""
    audit = FakeAuditSink()
    chat_id = uuid4()
    message_id = uuid4()
    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=_RaisingRetriever(),
        generator=FakeGenerator(),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 29, 10, 0, tzinfo=UTC)),
        audit=audit,
    )
    req = make_request(
        lane_override=Lane.POLICY,
        chat_id=chat_id,
        message_id=message_id,
        actor_hmac=_ACTOR,
    )

    _ = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert len(audit.started) == 1
    assert audit.refused == []
    assert audit.failed == [(chat_id, message_id, _ACTOR, "retriever_unavailable")]


async def test_audit_unexpected_exception_records_failed_then_reraises() -> None:
    """An unknown exception writes ``failed`` with code ``internal`` before re-raising."""
    audit = FakeAuditSink()
    chat_id = uuid4()
    message_id = uuid4()

    class _BuggyRetriever:
        async def retrieve(self, **_: Any) -> Sequence[EvidenceChunk]:
            raise RuntimeError("bug in retriever")

    ports = WeavePorts(
        classifier=policy_classifier(),
        retriever=_BuggyRetriever(),
        generator=FakeGenerator(),
        verifier=FakeQuoteVerifier(),
        clock=FakeClock(start=datetime(2026, 12, 29, 10, 0, tzinfo=UTC)),
        audit=audit,
    )
    req = make_request(
        lane_override=Lane.POLICY,
        chat_id=chat_id,
        message_id=message_id,
        actor_hmac=_ACTOR,
    )

    with pytest.raises(RuntimeError):
        _ = [e async for e in run_chat_answer(request=req, ports=ports)]

    assert len(audit.started) == 1
    assert audit.answered == []
    assert audit.refused == []
    assert audit.failed == [(chat_id, message_id, _ACTOR, "internal")]
