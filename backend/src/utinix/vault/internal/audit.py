"""Postgres adapter for `AuditRepository`: appends to the `utinix_audit` database.

Runs as a login in `utinix_audit_writer` (INSERT only). RLS limits each row to the org set for
its transaction; the chain fields are set by the database trigger, never here.

Owner: Vault (Indra).
"""

from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.ports import AuditEvent, ToolCall

_EVENT = text(
    "INSERT INTO audit.audit_event (org_id, at, actor_kind, actor_hmac, action, object_type, "
    "object_id, outcome, request_id, details) VALUES (:org_id, coalesce(:at, now()), "
    ":actor_kind, :actor_hmac, :action, :object_type, :object_id, :outcome, :request_id, "
    "CAST(:details AS jsonb))"
)
_TOOL_CALL = text(
    "INSERT INTO audit.tool_call_audit (org_id, at, run_id, tool, args_sha256, outcome, "
    "latency_ms, actor_hmac) VALUES (:org_id, coalesce(:at, now()), :run_id, :tool, "
    ":args_sha256, :outcome, :latency_ms, :actor_hmac)"
)


async def _as_org(conn: AsyncConnection, org_id: object) -> None:
    await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)})


class PostgresAuditRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def record(self, event: AuditEvent) -> None:
        async with self._engine.begin() as conn:
            await _as_org(conn, event.org_id)
            await conn.execute(
                _EVENT,
                {
                    "org_id": event.org_id,
                    "at": event.at,
                    "actor_kind": event.actor_kind,
                    "actor_hmac": event.actor_hmac,
                    "action": event.action,
                    "object_type": event.object_type,
                    "object_id": event.object_id,
                    "outcome": event.outcome,
                    "request_id": event.request_id,
                    "details": json.dumps(dict(event.details), sort_keys=True),
                },
            )

    async def record_tool_call(self, call: ToolCall) -> None:
        async with self._engine.begin() as conn:
            await _as_org(conn, call.org_id)
            await conn.execute(
                _TOOL_CALL,
                {
                    "org_id": call.org_id,
                    "at": call.at,
                    "run_id": call.run_id,
                    "tool": call.tool,
                    "args_sha256": call.args_sha256,
                    "outcome": call.outcome,
                    "latency_ms": call.latency_ms,
                    "actor_hmac": call.actor_hmac,
                },
            )
