"""Postgres adapter for `GatewayRequestRepository`: Conduit's request log (AD-GW-10).

Runs as `utinix_api`; RLS limits each insert to the org set for its transaction. The org is
the deployment's (one org per install in P0), fixed when the repository is built.

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.ports import GatewayRequestRow, require_aware

_INSERT = text(
    "INSERT INTO gateway.gateway_request (request_id, org_id, started_at, route, alias, model, "
    "user_hmac, department, reserved_tokens, prompt_tokens, completion_tokens, latency_ms, "
    "first_token_ms, outcome) VALUES (:request_id, :org_id, :started_at, :route, :alias, :model, "
    ":user_hmac, :department, :reserved_tokens, :prompt_tokens, :completion_tokens, :latency_ms, "
    ":first_token_ms, :outcome)"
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
                },
            )
