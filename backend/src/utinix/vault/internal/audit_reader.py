"""Postgres adapters for the audit log's readers.

`PostgresAuditReader` reads `utinix_audit` as a login in `utinix_auditor`: RLS limits it to the
org set for each transaction, and that role cannot write anything. `PostgresStaffDirectory`
reads display names from `utinix_main` as `utinix_api`, for labels only.

Owner: Vault (Indra).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any, cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    AUDIT_COUNT_CAP,
    ActorKind,
    AuditOutcome,
    AuditPage,
    AuditQuery,
    AuditRecord,
    DetailValue,
    SiemState,
    StaffName,
)

_COLUMNS = (
    "org_id, seq, at, actor_kind, actor_hmac, action, object_type, object_id, outcome, "
    "request_id, details, prev_hash, hash"
)


@asynccontextmanager
async def _begin(engine: AsyncEngine) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():  # a lost database is a 503 to the caller, not a bug
        async with engine.begin() as conn:
            yield conn


async def _as_org(conn: AsyncConnection, org_id: UUID) -> None:
    await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)})


def _like(value: str) -> str:
    """A substring pattern with LIKE's own wildcards taken literally."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _where(query: AuditQuery, *, paged: bool) -> tuple[str, dict[str, Any]]:
    clauses = ["org_id = :o", "at >= :since"]
    params: dict[str, Any] = {"o": query.org_id, "since": query.since}
    if paged and query.before_seq is not None:
        clauses.append("seq < :before")
        params["before"] = query.before_seq
    if query.text is not None:
        matches = [
            "action ILIKE :pat ESCAPE '\\'",
            "object_type ILIKE :pat ESCAPE '\\'",
            "object_id ILIKE :pat ESCAPE '\\'",
        ]
        params["pat"] = _like(query.text)
        if query.actors:
            matches.append("actor_hmac = ANY(:actors)")
            params["actors"] = sorted(query.actors)
        clauses.append("(" + " OR ".join(matches) + ")")
    return " AND ".join(clauses), params


def _record(r: Any) -> AuditRecord:
    return AuditRecord(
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


class PostgresAuditReader:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def page(self, query: AuditQuery) -> AuditPage:
        where, params = _where(query, paged=True)
        count_where, count_params = _where(query, paged=False)
        rows_sql = text(
            f"SELECT {_COLUMNS} FROM audit.audit_event WHERE {where} "  # noqa: S608 - constant fragments, values bound
            "ORDER BY seq DESC LIMIT :limit"
        )
        count_sql = text(
            f"SELECT count(*) FROM (SELECT 1 FROM audit.audit_event WHERE {count_where} "  # noqa: S608 - constant fragments, values bound
            "LIMIT :cap) AS matched"
        )
        async with _begin(self._engine) as conn:
            await _as_org(conn, query.org_id)
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            rows = await conn.execute(rows_sql, {**params, "limit": query.limit})
            records = [_record(r) for r in rows]
            counted = (
                await conn.execute(count_sql, {**count_params, "cap": AUDIT_COUNT_CAP + 1})
            ).scalar_one()
        capped = counted > AUDIT_COUNT_CAP
        return AuditPage(records, min(counted, AUDIT_COUNT_CAP), capped)

    async def siem_state(self, org_id: UUID) -> SiemState:
        async with _begin(self._engine) as conn:
            await _as_org(conn, org_id)
            head = (
                await conn.execute(
                    text("SELECT seq FROM audit.chain_head WHERE org_id = :o"), {"o": org_id}
                )
            ).scalar_one_or_none()
            cursor = (
                await conn.execute(
                    text(
                        "SELECT seq, sent_at, failed_at, last_error_code "
                        "FROM audit.siem_cursor WHERE org_id = :o"
                    ),
                    {"o": org_id},
                )
            ).one_or_none()
        if cursor is None:
            return SiemState(head or 0, 0, None, None, None)
        return SiemState(head or 0, cursor.seq, cursor.sent_at, cursor.failed_at,
                         cursor.last_error_code)  # fmt: skip


class PostgresStaffDirectory:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def names(self, org_id: UUID) -> Sequence[StaffName]:
        async with _begin(self._engine) as conn:
            await _as_org(conn, org_id)
            rows = await conn.execute(
                text("SELECT id::text AS id, display_name FROM identity.app_user ORDER BY id")
            )
            return [StaffName(r.id, r.display_name) for r in rows]
