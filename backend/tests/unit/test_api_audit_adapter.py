"""VaultAuditSink: Weave AuditSink -> Vault AuditRepository (CO-10, I-11).

Pins the row shape per outcome, the fail-safe (a repo failure is logged, not raised),
and the actor_hmac URL-safe encoding of ChatServices.user_hash.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from utinix.api.wiring import VaultAuditSink
from utinix.vault.fakes import FakeAuditRepository
from utinix.weave import RefusalType

pytestmark = pytest.mark.asyncio


_ACTOR = "a" * 32


async def test_record_started_writes_one_chat_message_row() -> None:
    repo = FakeAuditRepository()
    org = uuid4()
    request_id = uuid4()
    chat_id = uuid4()
    message_id = uuid4()
    sink = VaultAuditSink(repo=repo, org_id=org, request_id=request_id)

    await sink.record_started(chat_id=chat_id, message_id=message_id, actor_hmac=_ACTOR)

    assert len(repo.events) == 1
    event = repo.events[0]
    assert event.action == "chat.answer.started"
    assert event.object_type == "chat.message"
    assert event.outcome == "success"
    assert event.actor_kind == "user"
    assert event.actor_hmac == _ACTOR
    assert event.object_id == str(message_id)
    assert event.request_id == request_id
    assert event.details["chat_id"] == str(chat_id)


async def test_record_answered_includes_quote_count_and_output_tokens() -> None:
    repo = FakeAuditRepository()
    sink = VaultAuditSink(repo=repo, org_id=uuid4(), request_id=uuid4())

    await sink.record_answered(
        chat_id=uuid4(),
        message_id=uuid4(),
        actor_hmac=_ACTOR,
        quote_count=3,
        output_tokens=120,
    )

    assert repo.events[0].action == "chat.answer.answered"
    assert repo.events[0].details["quote_count"] == 3
    assert repo.events[0].details["output_tokens"] == 120


async def test_record_refused_encodes_refusal_type_as_code() -> None:
    repo = FakeAuditRepository()
    sink = VaultAuditSink(repo=repo, org_id=uuid4(), request_id=uuid4())

    await sink.record_refused(
        chat_id=uuid4(),
        message_id=uuid4(),
        actor_hmac=_ACTOR,
        refusal_type=RefusalType.NOT_FOUND,
    )

    assert repo.events[0].action == "chat.answer.refused"
    assert repo.events[0].details["refusal_type"] == "not_found"


async def test_record_failed_writes_chat_answer_failed_with_error_code() -> None:
    """#561: a failure row is outcome=failure and carries the error_code only (I-1)."""
    repo = FakeAuditRepository()
    sink = VaultAuditSink(repo=repo, org_id=uuid4(), request_id=uuid4())
    chat_id = uuid4()
    message_id = uuid4()

    await sink.record_failed(
        chat_id=chat_id,
        message_id=message_id,
        actor_hmac=_ACTOR,
        error_code="model_unavailable",
    )

    event = repo.events[0]
    assert event.action == "chat.answer.failed"
    assert event.object_type == "chat.message"
    assert event.outcome == "failure"
    assert event.actor_hmac == _ACTOR
    assert event.object_id == str(message_id)
    assert event.details == {"chat_id": str(chat_id), "error_code": "model_unavailable"}


async def test_repo_failure_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    repo = FakeAuditRepository(broken=True)
    sink = VaultAuditSink(repo=repo, org_id=uuid4(), request_id=uuid4())

    # Must not raise: an audit outage never aborts the user-visible answer (I-11 P0 trade-off).
    await sink.record_started(chat_id=uuid4(), message_id=uuid4(), actor_hmac=_ACTOR)
    assert repo.events == []
    assert any("audit_record_failed" in rec.message for rec in caplog.records)
