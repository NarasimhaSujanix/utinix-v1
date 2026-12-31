"""The audit relay (ADR 0013, I-11): what an outbox row becomes, and what an outage does."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from tests.unit.test_api_audit_log import world
from utinix.pulse import METRICS
from utinix.vault.fakes import FakeAuditRepository
from utinix.vault.internal.audit_outbox import OutboxRow, audit_event
from utinix.vault.ports import AuditEvent, AuditRepository, OutboxState
from utinix_server.audit_relay import actor_hasher, work

BACKEND = Path(__file__).parents[2]
ROW, ORG, USER, OTHER, THING = uuid4(), uuid4(), str(uuid4()), str(uuid4()), str(uuid4())
NOW = datetime.now(UTC)
hasher = actor_hasher(b"k" * 32)


def event(topic: str, at: datetime = NOW, **payload: object) -> AuditEvent:
    return audit_event(OutboxRow(ROW, ORG, topic, {"actor_id": USER, **payload}, at), hasher)


@pytest.mark.parametrize(
    ("topic", "key", "action", "object_type"),
    [
        ("change_request_applied", "change_request_id", "change_request.applied", "change_request"),
        ("collection_created", "collection_id", "collection.created", "collection"),
        ("document_reread", "document_version_id", "document.reread", "document"),
        ("feedback_closed", "message_id", "feedback.closed", "feedback"),
        ("ingestion_accepted", "job_id", "ingestion.accepted", "ingestion"),
        ("ingestion_rejected", "job_id", "ingestion.rejected", "ingestion"),
        ("knowledge_suggested", "suggestion_id", "knowledge.suggested", "knowledge"),
        ("knowledge_suggestion_decided", "suggestion_id", "knowledge_suggestion.decided",
         "knowledge_suggestion"),
        ("reading_accepted", "job_id", "reading.accepted", "reading"),
    ],
)  # fmt: skip
def test_each_decision_names_its_object_and_its_actor(
    topic: str, key: str, action: str, object_type: str
) -> None:
    made = event(f"audit.{topic}", NOW, **{key: THING}, chunk_count=3)
    assert (made.action, made.object_type, made.object_id) == (action, object_type, THING)
    assert (made.actor_kind, made.actor_hmac, made.at) == ("user", hasher(USER), NOW)
    assert made.details == {"outbox_id": str(ROW), "chunk_count": 3}


def test_every_topic_the_code_writes_is_covered_above() -> None:
    sources = [*(BACKEND / "migrations/versions").glob("*.py"), *(BACKEND / "src").rglob("*.py")]
    written = {
        found
        for path in sources
        for found in re.findall(r"'audit\.([a-z_]+)'", path.read_text(encoding="utf-8"))
    }
    covered = {
        case[0]
        for mark in test_each_decision_names_its_object_and_its_actor.pytestmark  # type: ignore[attr-defined]
        for case in mark.args[1]
    }
    assert written - {"event"} == covered  # 'audit.event' is the example in 0003's comment


def test_no_staff_id_reaches_the_trail() -> None:
    made = event("audit.knowledge_suggestion_decided", suggestion_id=THING, suggested_by=OTHER,
                 owner_id=OTHER)  # fmt: skip
    assert made.details["suggested_by_hmac"] == made.details["owner_hmac"] == hasher(OTHER)
    assert USER not in repr(made)
    assert OTHER not in repr(made)
    with pytest.raises(ValueError, match="_PEOPLE"):
        event("audit.ingestion_accepted", reviewed_by=OTHER)


async def test_the_hash_is_the_one_the_api_writes() -> None:
    chat = (await world()).chat
    assert actor_hasher(chat.hmac_key)(USER) == chat.actor_hmac_for(USER)


@pytest.mark.parametrize("value", ["some user text", ["a"], {"a": 1}])
def test_anything_but_codes_and_numbers_is_refused(value: object) -> None:
    with pytest.raises(ValueError, match="audit detail"):
        event("audit.ingestion_accepted", note=value)


def test_a_decision_too_old_for_the_trail_keeps_its_day() -> None:
    made = event("audit.ingestion_accepted", at=NOW - timedelta(days=40), job_id=THING)
    assert made.at is None
    assert made.details["happened_on"] == (NOW - timedelta(days=40)).date().isoformat()


class Outbox:
    """One waiting row; the audit database is down for the first try."""

    def __init__(self, stop: asyncio.Event) -> None:
        self.stop, self.tries, self.waiting = stop, 0, 1

    async def deliver_one(self, audit: AuditRepository) -> bool | None:
        self.tries += 1
        if self.tries == 1:
            raise ConnectionError("database unavailable")
        if not self.waiting:
            self.stop.set()
            return None
        self.waiting = 0
        return True

    async def state(self) -> OutboxState:
        return OutboxState(self.waiting, 0, 1000.0 * self.waiting)


async def test_an_outage_is_retried_and_shows_in_the_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[int, float]] = []

    def state(waiting: int, oldest_seconds: float) -> None:
        seen.append((waiting, oldest_seconds))

    monkeypatch.setattr("utinix_server.audit_relay.BACKOFF_SECONDS", (0.0,))
    monkeypatch.setattr(METRICS, "audit_outbox_state", state)
    stop = asyncio.Event()
    outbox = Outbox(stop)
    await asyncio.wait_for(work(outbox, FakeAuditRepository(), stop), timeout=5)
    assert outbox.tries == 3
    assert seen == [(1, 1000.0), (0, 0.0)]
