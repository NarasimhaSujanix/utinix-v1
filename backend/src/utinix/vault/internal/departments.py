"""Postgres adapter for the department list the LiteLLM team sync reads (#577).

Runs as `utinix_api` under the org's request context, with no user and no roles: RLS on
`identity.department` shows only that org's departments. Only codes are read, never names of
people. Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error


class PostgresDepartmentDirectory:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def codes(self, org_id: uuid.UUID) -> list[str]:
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                await conn.execute(
                    text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"), {"o": org_id}
                )
                rows = await conn.execute(
                    text("SELECT code FROM identity.department ORDER BY code")
                )
                return [str(code) for (code,) in rows]
