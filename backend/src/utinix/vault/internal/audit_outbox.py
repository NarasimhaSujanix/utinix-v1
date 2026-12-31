"""Copies `audit.*` rows of `ops.outbox` into the audit trail (ADR 0013, I-11).

An admin decision (a held document accepted, a collection created, a policy change applied)
writes its audit row to `ops.outbox` in its own transaction, because `utinix_audit` is another
database. Until this copies the row, the decision is not in the hash-chained trail or the SIEM.

Reads as `utinix_worker`, which may only mark delivery, never change what a row says. One row is
one transaction: claim it, append it to the audit trail, mark it sent. A crash between the last
two sends that one row again; both copies carry the same `outbox_id`. Rows are never dropped: one
that cannot be recorded is tried again, later each time, and the next rows go ahead.

Staff ids become the keyed hash the rest of the trail uses (I-1).

Owner: Vault (Indra).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import AuditEvent, AuditRepository, DetailValue, OutboxState

_CLAIM = text(
    "SELECT id, org_id, topic, payload, created_at FROM ops.outbox WHERE sent_at IS NULL "
    "AND topic LIKE 'audit.%' AND available_at <= now() ORDER BY created_at, id LIMIT 1 "
    "FOR UPDATE SKIP LOCKED"
)
_SENT = text(
    "UPDATE ops.outbox SET sent_at = now(), attempts = attempts + 1, last_error_code = NULL "
    "WHERE id = :id"
)
_FAILED = text(  # again after 1, 2, 4 ... minutes, at most an hour apart
    "UPDATE ops.outbox SET attempts = attempts + 1, last_error_code = :code, available_at = "
    "now() + least(interval '1 hour', interval '1 minute' * power(2, least(attempts, 6))) "
    "WHERE id = :id"
)
_STATE = text(
    "SELECT count(*) AS waiting, count(*) FILTER (WHERE attempts > 0) AS failing, "
    "coalesce(extract(epoch FROM now() - min(created_at)), 0)::float AS oldest "
    "FROM ops.outbox WHERE sent_at IS NULL AND topic LIKE 'audit.%'"
)
# Payload keys that hold a person's id, and the detail each becomes. `actor_id` is the actor.
_PEOPLE: Final = {"owner_id": "owner_hmac", "suggested_by": "suggested_by_hmac"}
# The payload key that names the object, where it is not `<object>_id`.
_OBJECT_ID: Final = {
    "document": "document_version_id",
    "feedback": "message_id",
    "ingestion": "job_id",
    "knowledge": "suggestion_id",
    "knowledge_suggestion": "suggestion_id",
    "reading": "job_id",
}
# The audit database refuses an event time older than 30 days.
_OLDEST_TIME: Final = timedelta(days=29)


@dataclass(frozen=True, slots=True)
class OutboxRow:
    id: UUID
    org_id: UUID
    topic: str
    payload: Mapping[str, object]
    created_at: datetime


def audit_event(row: OutboxRow, actor_hmac: Callable[[str], str]) -> AuditEvent:
    """`audit.ingestion_accepted` becomes the action `ingestion.accepted`. ValueError when the
    payload holds anything but ids, codes and numbers."""
    object_type, _, verb = row.topic.removeprefix("audit.").rpartition("_")
    if not object_type:
        raise ValueError("an audit topic is audit.<object>_<what happened>")
    rest = dict(row.payload)
    actor = rest.pop("actor_id", None)
    object_id = rest.pop(_OBJECT_ID.get(object_type, f"{object_type}_id"), None)
    details: dict[str, DetailValue] = {"outbox_id": str(row.id)}
    for key, value in rest.items():
        if value is not None and not isinstance(value, str | int):
            raise ValueError("an audit detail is a code, an id, a number or a boolean")
        if key not in _PEOPLE and key.endswith(("_by", "user_id")):
            raise ValueError("a person's id needs an entry in _PEOPLE")
        if key in _PEOPLE:
            details[_PEOPLE[key]] = None if value is None else actor_hmac(str(value))
        else:
            details[key] = value
    late = datetime.now(UTC) - row.created_at > _OLDEST_TIME
    if late:
        details["happened_on"] = row.created_at.date().isoformat()
    return AuditEvent(
        org_id=row.org_id,
        action=f"{object_type}.{verb}",
        object_type=object_type,
        outcome="success",
        actor_kind="system" if actor is None else "user",
        actor_hmac=None if actor is None else actor_hmac(str(actor)),
        object_id=None if object_id is None else str(object_id),
        at=None if late else row.created_at,
        details=details,
    )


class PostgresAuditOutbox:
    def __init__(self, engine: AsyncEngine, actor_hmac: Callable[[str], str]) -> None:
        self._engine = engine
        self._actor_hmac = actor_hmac

    async def deliver_one(self, audit: AuditRepository) -> bool | None:
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                found: Any = (await conn.execute(_CLAIM)).one_or_none()
                if found is None:
                    return None
                row = OutboxRow(*found)
                try:
                    await audit.record(audit_event(row, self._actor_hmac))
                except (ValueError, DBAPIError) as error:
                    if isinstance(error, DBAPIError):
                        _raise_outage(error)  # an outage is not the row's fault
                    await conn.execute(_FAILED, {"id": row.id, "code": type(error).__name__})
                    return False
                await conn.execute(_SENT, {"id": row.id})
                return True

    async def state(self) -> OutboxState:
        with outages_as_connection_error():
            async with self._engine.connect() as conn:
                row = (await conn.execute(_STATE)).one()
        return OutboxState(row.waiting, row.failing, row.oldest)


def _raise_outage(error: DBAPIError) -> None:
    """Raises `ConnectionError` when `error` is an outage; returns when the row was refused."""
    try:
        with outages_as_connection_error():
            raise error
    except DBAPIError:
        return
