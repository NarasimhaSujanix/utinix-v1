"""Postgres adapters for Conduit's request log (AD-GW-10): the writer and the admin reader.

Both run as `utinix_api`. The writer's org is the deployment's (one org per install in P0),
fixed when the repository is built; RLS limits each insert to it. The reader runs every query
under the caller's organisation and roles, so RLS decides who sees the log (platform admins,
budget owners, auditors) and nothing here checks a role in Python (I-5).

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    Caller,
    GatewayRequestEntry,
    GatewayRequestGroup,
    GatewayRequestGroupBy,
    GatewayRequestQuery,
    GatewayRequestRow,
    require_aware,
)

_INSERT = text(
    "INSERT INTO gateway.gateway_request (request_id, org_id, started_at, route, alias, model, "
    "user_hmac, department, reserved_tokens, prompt_tokens, completion_tokens, latency_ms, "
    "first_token_ms, outcome, message_id, provider, cost_inr, litellm_call_id) "
    "VALUES (:request_id, :org_id, :started_at, :route, :alias, :model, :user_hmac, :department, "
    ":reserved_tokens, "
    ":prompt_tokens, :completion_tokens, :latency_ms, :first_token_ms, :outcome, :message_id, "
    ":provider, :cost_inr, :litellm_call_id)"
)


class PostgresGatewayRequestRepository:
    def __init__(self, engine: AsyncEngine, org_id: uuid.UUID) -> None:
        self._engine = engine
        self._org_id = org_id

    async def write(self, record: GatewayRequestRow) -> None:
        require_aware(record.started_at)
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.org_id', :o, true)"), {"o": str(self._org_id)}
            )
            await conn.execute(
                _INSERT,
                {
                    "request_id": record.request_id,
                    "org_id": self._org_id,
                    "started_at": record.started_at,
                    "route": record.route,
                    "alias": record.alias,
                    "model": record.model,
                    "user_hmac": record.user_hmac,
                    "department": record.department,
                    "reserved_tokens": record.reserved_tokens,
                    "prompt_tokens": record.prompt_tokens,
                    "completion_tokens": record.completion_tokens,
                    "latency_ms": record.latency_ms,
                    "first_token_ms": record.first_token_ms,
                    "outcome": record.outcome,
                    "message_id": record.message_id,
                    "provider": record.provider,
                    "cost_inr": record.cost_inr,
                    "litellm_call_id": record.litellm_call_id,
                },
            )


_COLUMNS: Final = (
    "request_id, started_at, route, alias, model, user_hmac, department, reserved_tokens, "
    "prompt_tokens, completion_tokens, latency_ms, first_token_ms, outcome"
)
_PAGE = text(
    f"SELECT {_COLUMNS} FROM gateway.gateway_request "  # noqa: S608 - a fixed column list
    "WHERE started_at >= :since AND started_at < :until "
    "AND (CAST(:alias AS text) IS NULL OR alias = :alias) "
    "AND (CAST(:outcome AS text) IS NULL OR outcome = :outcome) "
    "AND (CAST(:department AS text) IS NULL OR department = :department) "
    "AND (CAST(:after_t AS timestamptz) IS NULL "
    "     OR (started_at, request_id) < (CAST(:after_t AS timestamptz), CAST(:after_id AS uuid))) "
    "ORDER BY started_at DESC, request_id DESC LIMIT :n"
)
_ONE = text(
    f"SELECT {_COLUMNS} FROM gateway.gateway_request "  # noqa: S608 - a fixed column list
    "WHERE request_id = :request_id LIMIT 1"
)
# The group column comes from this fixed table, never from the caller's text.
_GROUP_COLUMN: Final[dict[GatewayRequestGroupBy, str]] = {
    "alias": "alias",
    "department": "department",
    "outcome": "outcome",
    "day": "to_char(started_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD')",
    "hour": "to_char(started_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD\"T\"HH24')",
}
_TOTALS: Final = {
    by: text(
        f"SELECT {column} AS key, alias, count(*) AS requests, "  # noqa: S608 - fixed columns
        "coalesce(sum(prompt_tokens), 0) AS prompt_tokens, "
        "coalesce(sum(completion_tokens), 0) AS completion_tokens, "
        "percentile_disc(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_latency_ms, "
        "percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_latency_ms, "
        "percentile_disc(0.95) WITHIN GROUP (ORDER BY first_token_ms) AS p95_first_token_ms, "
        "max(started_at) AS last_started_at "
        "FROM gateway.gateway_request WHERE started_at >= :since AND started_at < :until "
        "GROUP BY 1, 2 ORDER BY 1 NULLS LAST, 2"
    )
    for by, column in _GROUP_COLUMN.items()
}


@asynccontextmanager
async def _as(engine: AsyncEngine, caller: Caller) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():
        async with engine.begin() as conn:
            await conn.execute(
                text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
                {"o": caller.org_id, "u": caller.user_id, "r": sorted(caller.roles)},
            )
            yield conn


class PostgresGatewayRequestReader:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def page(self, caller: Caller, query: GatewayRequestQuery) -> list[GatewayRequestEntry]:
        after_t, after_id = query.after if query.after is not None else (None, None)
        async with _as(self._engine, caller) as conn:
            rows = await conn.execute(
                _PAGE,
                {
                    "since": query.since,
                    "until": query.until,
                    "alias": query.alias,
                    "outcome": query.outcome,
                    "department": query.department,
                    "after_t": after_t,
                    "after_id": after_id,
                    "n": query.limit,
                },
            )
            return [GatewayRequestEntry(**dict(r)) for r in rows.mappings()]

    async def one(self, caller: Caller, request_id: uuid.UUID) -> GatewayRequestEntry | None:
        async with _as(self._engine, caller) as conn:
            row = (await conn.execute(_ONE, {"request_id": request_id})).mappings().first()
            return None if row is None else GatewayRequestEntry(**dict(row))

    async def totals(
        self, caller: Caller, since: datetime, until: datetime, by: GatewayRequestGroupBy
    ) -> list[GatewayRequestGroup]:
        require_aware(since)
        require_aware(until)
        async with _as(self._engine, caller) as conn:
            rows = await conn.execute(_TOTALS[by], {"since": since, "until": until})
            return [
                GatewayRequestGroup(
                    key=r["key"],
                    alias=r["alias"],
                    requests=int(r["requests"]),
                    prompt_tokens=int(r["prompt_tokens"]),
                    completion_tokens=int(r["completion_tokens"]),
                    p50_latency_ms=r["p50_latency_ms"],
                    p95_latency_ms=r["p95_latency_ms"],
                    p95_first_token_ms=r["p95_first_token_ms"],
                    last_started_at=r["last_started_at"],
                )
                for r in rows.mappings()
            ]
