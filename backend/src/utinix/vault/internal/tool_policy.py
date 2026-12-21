"""Connector tool policy in `integration.tool_policy` (migration 0018, #268).

Every call opens its own transaction under the caller's request context, so RLS decides what
is visible: a person's own settings and the org's blocks, never another person's. Nothing is
cached, so a block or a change takes effect on the very next tool call (fail closed).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import cast
from uuid import UUID

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import TOOL_KEY, Caller, PersonalToolPolicy, ToolPolicy

ADMINS = frozenset({"platform_admin", "security_admin"})
PERSONAL: frozenset[str] = frozenset({"always", "ask", "blocked"})


@asynccontextmanager
async def _as(engine: AsyncEngine, caller: Caller) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():
        async with engine.begin() as conn:
            await conn.execute(
                sql("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
                {"o": caller.org_id, "u": caller.user_id, "r": sorted(caller.roles)},
            )
            yield conn


def _check_tool(tool: str) -> None:
    if not TOOL_KEY.fullmatch(tool):
        raise ValueError("bad tool key: 1 to 128 letters, digits and _ . : / -")


def effective(enabled: bool, org_block: bool, mine: str | None) -> ToolPolicy | None:
    """The rule both the store and the fake follow: admin precedence, then the person's own."""
    if not enabled or org_block:
        return "blockedByAdmin"
    return cast("ToolPolicy | None", mine)


class PostgresToolPolicyStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @staticmethod
    async def _enabled(conn: AsyncConnection, connector_id: UUID) -> bool | None:
        """The connector's switch, or None when it is not in the caller's organisation."""
        found = await conn.execute(
            sql("SELECT enabled FROM integration.connector WHERE id = :c"), {"c": connector_id}
        )
        return cast("bool | None", found.scalar_one_or_none())

    async def _require_connector(self, conn: AsyncConnection, connector_id: UUID) -> None:
        if not await self._enabled(conn, connector_id):
            raise ValueError("no such enabled connector in this organisation")

    async def policy(self, caller: Caller, connector_id: UUID, tool: str) -> ToolPolicy | None:
        if not TOOL_KEY.fullmatch(tool):
            return None
        async with _as(self._engine, caller) as conn:
            enabled = await self._enabled(conn, connector_id)
            if enabled is None:
                return None
            rows = await conn.execute(
                sql(
                    "SELECT owner_user_id IS NULL AS org_wide, policy "
                    "FROM integration.tool_policy WHERE connector_id = :c AND tool = :t"
                ),
                {"c": connector_id, "t": tool},
            )
            found = rows.all()
        org_block = any(r.org_wide for r in found)
        mine = next((str(r.policy) for r in found if not r.org_wide), None)
        return effective(enabled, org_block, mine)

    async def policies(self, caller: Caller, connector_id: UUID) -> dict[str, ToolPolicy]:
        async with _as(self._engine, caller) as conn:
            enabled = await self._enabled(conn, connector_id)
            if enabled is None:
                return {}
            rows = await conn.execute(
                sql(
                    "SELECT tool, owner_user_id IS NULL AS org_wide, policy "
                    "FROM integration.tool_policy WHERE connector_id = :c ORDER BY tool"
                ),
                {"c": connector_id},
            )
            found = rows.all()
        blocked = {str(r.tool) for r in found if r.org_wide}
        mine = {str(r.tool): str(r.policy) for r in found if not r.org_wide}
        result: dict[str, ToolPolicy] = {}
        for tool in sorted(blocked | set(mine)):
            value = effective(enabled, tool in blocked, mine.get(tool))
            if value is not None:
                result[tool] = value
        return result

    async def set_policy(
        self, caller: Caller, connector_id: UUID, tool: str, policy: PersonalToolPolicy
    ) -> None:
        _check_tool(tool)
        if policy not in PERSONAL:
            raise ValueError("a person's policy is always, ask or blocked")
        if caller.user_id is None:
            raise PermissionError("a worker has no own tool settings")
        async with _as(self._engine, caller) as conn:
            await self._require_connector(conn, connector_id)
            await conn.execute(
                sql(
                    "INSERT INTO integration.tool_policy "
                    "(org_id, connector_id, tool, owner_user_id, policy, set_by) "
                    "VALUES (:o, :c, :t, :u, :p, :u) "
                    "ON CONFLICT (org_id, connector_id, tool, owner_user_id) "
                    "DO UPDATE SET policy = EXCLUDED.policy, set_by = EXCLUDED.set_by"
                ),
                {"o": caller.org_id, "c": connector_id, "t": tool, "u": caller.user_id,
                 "p": policy},
            )  # fmt: skip

    async def clear_policy(self, caller: Caller, connector_id: UUID, tool: str) -> bool:
        if caller.user_id is None or not TOOL_KEY.fullmatch(tool):
            return False
        async with _as(self._engine, caller) as conn:
            gone = await conn.execute(
                sql(
                    "DELETE FROM integration.tool_policy "
                    "WHERE connector_id = :c AND tool = :t AND owner_user_id = :u"
                ),
                {"c": connector_id, "t": tool, "u": caller.user_id},
            )
            return gone.rowcount > 0

    def _require_admin(self, caller: Caller) -> None:
        if caller.user_id is None or not caller.roles & ADMINS:
            raise PermissionError("only platform and security admins block tools for everyone")

    async def block_for_org(self, caller: Caller, connector_id: UUID, tool: str) -> None:
        _check_tool(tool)
        self._require_admin(caller)
        async with _as(self._engine, caller) as conn:
            if await self._enabled(conn, connector_id) is None:
                raise ValueError("no such connector in this organisation")
            await conn.execute(
                sql(
                    "INSERT INTO integration.tool_policy "
                    "(org_id, connector_id, tool, owner_user_id, policy, set_by) "
                    "VALUES (:o, :c, :t, NULL, 'blockedByAdmin', :u) "
                    "ON CONFLICT (org_id, connector_id, tool, owner_user_id) DO NOTHING"
                ),
                {"o": caller.org_id, "c": connector_id, "t": tool, "u": caller.user_id},
            )

    async def unblock_for_org(self, caller: Caller, connector_id: UUID, tool: str) -> bool:
        self._require_admin(caller)
        if not TOOL_KEY.fullmatch(tool):
            return False
        async with _as(self._engine, caller) as conn:
            gone = await conn.execute(
                sql(
                    "DELETE FROM integration.tool_policy "
                    "WHERE connector_id = :c AND tool = :t AND owner_user_id IS NULL"
                ),
                {"c": connector_id, "t": tool},
            )
            return gone.rowcount > 0
