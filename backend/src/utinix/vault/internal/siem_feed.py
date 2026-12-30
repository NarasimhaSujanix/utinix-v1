"""Postgres adapter for `AuditFeed`: reads `utinix_audit` in chain order for the SIEM shipper.

Runs as a login in `utinix_audit_shipper`. It may list every org's chain head; rows and cursors
are read per org under RLS (`app.org_id` set for each transaction).

Owner: Vault (Indra).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.ports import (
    ActorKind,
    AuditOutcome,
    AuditRecord,
    ChainPosition,
    DetailValue,
)

_ERROR_CODE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

_HEADS = text("SELECT org_id, seq FROM audit.chain_head ORDER BY org_id")
_CURSOR = text("SELECT seq FROM audit.siem_cursor WHERE org_id = :o")
_START = text("INSERT INTO audit.siem_cursor (org_id) VALUES (:o) ON CONFLICT (org_id) DO NOTHING")
_SKIP_REMOVED = text(
    "UPDATE audit.siem_cursor c SET seq = a.seq FROM audit.chain_anchor a "
    "WHERE c.org_id = :o AND a.org_id = c.org_id AND c.seq < a.seq"
)
_ROWS = text(
    "SELECT org_id, seq, at, actor_kind, actor_hmac, action, object_type, object_id, outcome, "
    "request_id, details, prev_hash, hash FROM audit.audit_event "
    "WHERE org_id = :o AND seq > :s ORDER BY seq LIMIT :n"
)
_ACK = text(
    "INSERT INTO audit.siem_cursor (org_id, seq, sent_at) VALUES (:o, :s, now()) "
    "ON CONFLICT (org_id) DO UPDATE SET seq = EXCLUDED.seq, sent_at = now(), "
    "failed_at = NULL, last_error_code = NULL"
)
_FAIL = text(
    "INSERT INTO audit.siem_cursor (org_id, failed_at, last_error_code) VALUES (:o, now(), :c) "
    "ON CONFLICT (org_id) DO UPDATE SET failed_at = now(), "
    "last_error_code = EXCLUDED.last_error_code"
)


async def _as_org(conn: AsyncConnection, org_id: UUID) -> None:
    await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)})


class PostgresAuditFeed:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def positions(self) -> Sequence[ChainPosition]:
        """Every org with a chain. An org seen for the first time gets a cursor at 0, so from
        then on retention keeps its rows until they are sent.

        Rows retention removed before that are gone, so the cursor starts after the last of them
        (`chain_anchor`). Only the anchor may move it past unsent rows: rows missing for any
        other reason stay counted as behind, and the alert fires."""
        async with self._engine.begin() as conn:
            heads = [(cast(UUID, r[0]), cast(int, r[1])) for r in await conn.execute(_HEADS)]
            out: list[ChainPosition] = []
            for org_id, head in heads:
                await _as_org(conn, org_id)
                await conn.execute(_START, {"o": org_id})
                await conn.execute(_SKIP_REMOVED, {"o": org_id})
                sent = (await conn.execute(_CURSOR, {"o": org_id})).scalar_one()
                out.append(ChainPosition(org_id=org_id, head=head, sent=cast(int, sent)))
            return out

    async def read_after(self, org_id: UUID, seq: int, limit: int) -> Sequence[AuditRecord]:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        async with self._engine.begin() as conn:
            await _as_org(conn, org_id)
            rows = await conn.execute(_ROWS, {"o": org_id, "s": seq, "n": limit})
            return [
                AuditRecord(
                    org_id=r.org_id,
                    seq=r.seq,
                    at=r.at,
                    actor_kind=cast(ActorKind, r.actor_kind),
                    actor_hmac=r.actor_hmac,
                    action=r.action,
                    object_type=r.object_type,
                    object_id=r.object_id,
                    outcome=cast(AuditOutcome, r.outcome),
                    request_id=r.request_id,
                    details=cast(Mapping[str, DetailValue], r.details),
                    prev_hash=r.prev_hash,
                    hash=r.hash,
                )
                for r in rows
            ]

    async def acknowledge(self, org_id: UUID, seq: int) -> None:
        async with self._engine.begin() as conn:
            await _as_org(conn, org_id)
            await conn.execute(_ACK, {"o": org_id, "s": seq})

    async def note_failure(self, org_id: UUID, code: str) -> None:
        if not _ERROR_CODE.match(code):
            raise ValueError("failure code must be a short snake_case code")
        async with self._engine.begin() as conn:
            await _as_org(conn, org_id)
            await conn.execute(_FAIL, {"o": org_id, "c": code})
