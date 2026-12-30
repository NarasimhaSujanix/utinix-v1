"""Postgres adapter for `PolicyValueReader`: current policy values (migration 0009, I-9).

Runs as `utinix_api`, which may only `SELECT` from `governance.policy_value`; RLS shows the
rows of the org set for the transaction. The org is the deployment's (one org per install in
P0), fixed when the reader is built. Nothing is cached here; callers decide how long to keep
a value.

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error

_SELECT = text("SELECT value FROM governance.policy_value WHERE key = :k AND scope = :s")


class PostgresPolicyValueReader:
    def __init__(self, engine: AsyncEngine, org_id: uuid.UUID) -> None:
        self._engine = engine
        self._org_id = org_id

    async def read(self, key: str, scope: str) -> object | None:
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                await conn.execute(
                    text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"),
                    {"o": self._org_id},
                )
                found = await conn.execute(_SELECT, {"k": key, "s": scope})
                value: object | None = found.scalar_one_or_none()
        return value
