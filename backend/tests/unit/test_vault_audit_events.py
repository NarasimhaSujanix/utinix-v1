"""AuditEvent and ToolCall refuse content; the fake behaves like the adapter."""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest

from utinix.vault.fakes import FakeAuditRepository
from utinix.vault.ports import AuditEvent, ToolCall

ORG = uuid.uuid4()


def event(**changes: object) -> AuditEvent:
    values: dict[str, object] = {
        "org_id": ORG,
        "action": "change_request.applied",
        "object_type": "change_request",
        "outcome": "success",
        "actor_kind": "user",
        "actor_hmac": "k3J9xQ2mT8vW1zYb",
        "details": {"version": 2, "kind": "release_gate"},
    }
    values.update(changes)
    return AuditEvent(**values)  # type: ignore[arg-type] - test builder over kwargs


def test_codes_and_ids_are_accepted() -> None:
    assert event().details["version"] == 2


@pytest.mark.parametrize(
    "details",
    [{"question": "how many leave days do I get"}, {"Bad-Key": "x"}, {"note": "a" * 121}],
)
def test_prose_and_bad_keys_are_rejected(details: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="audit detail"):
        event(details=details)


def test_user_actor_needs_an_hmac_and_others_must_not_have_one() -> None:
    with pytest.raises(ValueError, match="actor_hmac"):
        event(actor_hmac=None)
    with pytest.raises(ValueError, match="actor_hmac"):
        event(actor_kind="system")


def test_naive_time_and_bad_digest_are_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        event(at=datetime(2026, 12, 15))  # noqa: DTZ001 - naive on purpose
    with pytest.raises(ValueError, match="SHA-256"):
        ToolCall(ORG, uuid.uuid4(), "billing.lookup", "not-a-digest", "success", 10)


async def test_fake_records_and_simulates_outage() -> None:
    fake = FakeAuditRepository()
    await fake.record(event())
    await fake.record_tool_call(
        ToolCall(ORG, uuid.uuid4(), "billing.lookup", "a" * 64, "success", 9)
    )
    assert len(fake.events) == 1
    assert len(fake.tool_calls) == 1
    fake.broken = True
    with pytest.raises(ConnectionError):
        await fake.record(event())


@pytest.mark.parametrize(
    "changes",
    [
        {"action": "Leave Request Approved"},
        {"object_type": "x"},
        {"object_id": "9" * 201},
        {"actor_hmac": "rajesh@example.com"},
    ],
)
def test_event_fields_match_the_database_checks(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"must be|longer than"):
        event(**changes)


@pytest.mark.parametrize(
    "changes", [{"tool": "Search Docs"}, {"latency_ms": -1}, {"actor_hmac": "short"}]
)
def test_tool_call_fields_match_the_database_checks(changes: dict[str, object]) -> None:
    values: dict[str, object] = {
        "org_id": ORG,
        "run_id": uuid.uuid4(),
        "tool": "search.docs",
        "args_sha256": "0" * 64,
        "outcome": "success",
        "latency_ms": 5,
    }
    values.update(changes)
    with pytest.raises(ValueError, match="must"):
        ToolCall(**values)  # type: ignore[arg-type] - test builder over kwargs
