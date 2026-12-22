"""Postgres adapters for `MessageEventBuffer` and `WorkflowStepLog` (migration 0019, #306).

Run as `utinix_api`. Every call is one transaction under the caller's verified org and user, so
RLS limits it to their own rows: a chat that is not theirs, or is deleted, looks like no chat;
an event older than five minutes is not returned by the policy itself. Payloads are validated
here and stored as `jsonb`; nothing here logs them (I-1). Outages raise `ConnectionError` (#86).

Owner: Vault (Indra).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import cast
from uuid import UUID

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    BufferedEvent,
    Requester,
    SseEventType,
    WorkflowStep,
    WorkflowStepType,
    check_event,
    check_step,
)


@asynccontextmanager
async def _as_user(engine: AsyncEngine, who: Requester) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():
        async with engine.begin() as conn:
            await conn.execute(
                sql("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
                {"o": who.org_id, "u": who.user_id},
            )
            yield conn


class PostgresMessageEventBuffer:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def append(
        self, who: Requester, chat_id: UUID, message_id: UUID, event: BufferedEvent
    ) -> bool:
        payload = check_event(event)
        async with _as_user(self._engine, who) as conn:
            live = await conn.execute(
                sql("SELECT 1 FROM conversation.chat WHERE id = :c AND deleted_at IS NULL"),
                {"c": chat_id},
            )
            if live.first() is None:
                raise LookupError("chat not found for this user")
            added = await conn.execute(
                sql("INSERT INTO conversation.message_event (message_id, seq, org_id, user_id, "
                    "chat_id, event_type, payload) VALUES (:m, :s, :o, :u, :c, :t, "
                    "CAST(:p AS jsonb)) ON CONFLICT (message_id, seq) DO NOTHING"),
                {"m": message_id, "s": event.seq, "o": who.org_id, "u": who.user_id,
                 "c": chat_id, "t": event.event_type, "p": payload},
            )  # fmt: skip
            return added.rowcount == 1

    async def replay(
        self, who: Requester, message_id: UUID, after_seq: int = -1
    ) -> list[BufferedEvent]:
        async with _as_user(self._engine, who) as conn:
            rows = await conn.execute(
                sql("SELECT seq, event_type, payload FROM conversation.message_event "
                    "WHERE message_id = :m AND seq > :a ORDER BY seq"),
                {"m": message_id, "a": after_seq},
            )  # fmt: skip
            return [
                BufferedEvent(r.seq, cast("SseEventType", r.event_type), r.payload) for r in rows
            ]


class PostgresWorkflowStepLog:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def record(
        self,
        who: Requester,
        workflow_id: UUID,
        step_key: str,
        step_type: WorkflowStepType,
        payload: Mapping[str, object],
    ) -> bool:
        body = check_step(step_key, step_type, payload)
        async with _as_user(self._engine, who) as conn:
            added = await conn.execute(
                sql("INSERT INTO conversation.workflow_step (workflow_id, step_key, org_id, "
                    "user_id, step_type, payload) VALUES (:w, :k, :o, :u, :t, CAST(:p AS jsonb)) "
                    "ON CONFLICT (workflow_id, step_key) DO NOTHING"),
                {"w": workflow_id, "k": step_key, "o": who.org_id, "u": who.user_id,
                 "t": step_type, "p": body},
            )  # fmt: skip
            return added.rowcount == 1

    async def steps(self, who: Requester, workflow_id: UUID) -> list[WorkflowStep]:
        async with _as_user(self._engine, who) as conn:
            rows = await conn.execute(
                sql("SELECT step_key, step_type, payload, created_at "
                    "FROM conversation.workflow_step WHERE workflow_id = :w "
                    "ORDER BY created_at, step_key"),
                {"w": workflow_id},
            )  # fmt: skip
            return [
                WorkflowStep(
                    r.step_key, cast("WorkflowStepType", r.step_type), r.payload, r.created_at
                )
                for r in rows
            ]
