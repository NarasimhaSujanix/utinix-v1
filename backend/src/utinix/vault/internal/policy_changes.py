"""Postgres adapter for `PolicyChanges`: four-eyes changes to a policy value (I-9, #779).

Uses the `governance` tables of migration 0009, which hold the rule themselves: a trigger refuses
the proposer's own approval, RLS lets an approver act only in a role they hold, and only
`governance.apply_change_request()` writes a value. That function also adds the `ops.outbox`
audit row (ids, key and version; never the value, I-1).

A change carries the version it was edited from. Changes to one key are approved one at a time
(an advisory lock), so a change made from an older version is refused instead of silently undoing
the one approved before it.

Owner: Vault (Indra).
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    AppliedPolicyChange,
    Caller,
    PolicyChange,
    PolicyChangeStale,
    PolicyVersion,
    check_policy_change,
    policy_change_body,
)

_OPEN = "status = 'pending' AND expires_at > now()"
_CHANGE = (
    "SELECT id, target_ref, scope, diff->'after' AS value, (diff->>'base_version')::int AS base, "
    "proposer_id, reason, required->0->>'role' AS approver_role, created_at, expires_at "
    "FROM governance.change_request WHERE diff ? 'base_version' AND "
)
_CURRENT = (
    "SELECT value, version, applied_cr_id AS change_id, applied_at FROM governance.policy_value "
    "WHERE key = :k AND scope = :s"
)
_HISTORY = (
    "SELECT diff->'after' AS value, (diff->>'base_version')::int + 1 AS version, id AS change_id, "
    "applied_at FROM governance.change_request WHERE target_ref = :k AND scope = :s "
    "AND status = 'applied' AND diff ? 'base_version' ORDER BY version DESC LIMIT :n"
)


def _version(r: Any) -> PolicyVersion:
    return PolicyVersion(r.value, r.version, r.change_id, r.applied_at)


def _change(r: Any, live: int) -> PolicyChange:
    return PolicyChange(r.id, r.target_ref, r.scope, r.value, r.base, r.proposer_id, r.reason,
                        r.approver_role, r.created_at, r.expires_at, r.base != live)  # fmt: skip


async def _live_version(conn: AsyncConnection, key: str, scope: str) -> int:
    found = (await conn.execute(text(_CURRENT), {"k": key, "s": scope})).one_or_none()
    return found.version if found else 0


class PostgresPolicyChanges:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def _as(self, caller: Caller) -> AsyncGenerator[AsyncConnection]:
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                await conn.execute(
                    text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
                    {"o": caller.org_id, "u": caller.user_id, "r": sorted(caller.roles)},
                )
                yield conn

    async def current(self, org_id: UUID, key: str, scope: str = "org") -> PolicyVersion | None:
        async with self._as(Caller(org_id, None)) as conn:
            found = (await conn.execute(text(_CURRENT), {"k": key, "s": scope})).one_or_none()
        return _version(found) if found else None

    async def propose(  # noqa: PLR0913 - keyword-only: one change request
        self, caller: Caller, key: str, value: object, *, base_version: int, reason: str,
        approver_role: str, scope: str = "org",
    ) -> PolicyChange:  # fmt: skip
        check_policy_change(caller, key, scope, reason, approver_role)
        diff = f'{{"base_version": {int(base_version)}, "after": {policy_change_body(value)}}}'
        async with self._as(caller) as conn:
            live = await _live_version(conn, key, scope)
            if base_version != live:
                raise PolicyChangeStale(live)
            made = await conn.execute(
                text("INSERT INTO governance.change_request (org_id, kind, target_ref, scope, "
                     "diff, proposer_id, reason, required) VALUES (:o, :kind, :k, :s, "
                     "CAST(:d AS jsonb), :u, :why, CAST(:req AS jsonb)) RETURNING id"),
                {"o": caller.org_id, "kind": key.replace(".", "_")[:64], "k": key, "s": scope,
                 "d": diff, "u": caller.user_id, "why": reason,
                 "req": json.dumps([{"role": approver_role, "count": 1}])},
            )  # fmt: skip
            row = await conn.execute(text(_CHANGE + "id = :c"), {"c": made.scalar_one()})
            return _change(row.one(), live)

    async def waiting(self, caller: Caller, key: str, scope: str = "org") -> Sequence[PolicyChange]:
        async with self._as(caller) as conn:
            live = await _live_version(conn, key, scope)
            rows = await conn.execute(
                text(_CHANGE + f"target_ref = :k AND scope = :s AND {_OPEN} "
                     "ORDER BY created_at, id LIMIT 100"),
                {"k": key, "s": scope},
            )  # fmt: skip
            return [_change(r, live) for r in rows]

    async def _open_change(self, conn: AsyncConnection, change_id: UUID) -> PolicyChange:
        """The open change, locked together with every other change to its key."""
        find = text(_CHANGE + f"id = :c AND {_OPEN}")
        seen = (await conn.execute(find, {"c": change_id})).one_or_none()
        if seen is None:
            raise LookupError("no such open change")
        await conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended("
                 "'policy_change:' || ops.current_org() || ':' || :k || ':' || :s, 0))"),
            {"k": seen.target_ref, "s": seen.scope},
        )  # fmt: skip
        # Read again: it may have been decided while this one waited for the lock.
        row = (await conn.execute(find, {"c": change_id})).one_or_none()
        if row is None:
            raise LookupError("no such open change")
        return _change(row, await _live_version(conn, seen.target_ref, seen.scope))

    @staticmethod
    async def _decide(
        conn: AsyncConnection, caller: Caller, change: PolicyChange, decision: str
    ) -> None:
        await conn.execute(
            text("INSERT INTO governance.change_approval (change_request_id, org_id, "
                 "approver_id, role, decision) VALUES (:c, :o, :u, :r, :d)"),
            {"c": change.id, "o": caller.org_id, "u": caller.user_id,
             "r": change.approver_role, "d": decision},
        )  # fmt: skip

    async def approve(self, caller: Caller, change_id: UUID) -> AppliedPolicyChange:
        async with self._as(caller) as conn:
            change = await self._open_change(conn, change_id)
            change.check_approver(caller)
            if change.stale:
                raise PolicyChangeStale(await _live_version(conn, change.key, change.scope))
            await self._decide(conn, caller, change, "approve")
            await conn.execute(text("SELECT governance.apply_change_request(:c)"), {"c": change_id})
            live = await conn.execute(text(_CURRENT), {"k": change.key, "s": change.scope})
            return AppliedPolicyChange(_version(live.one()), change.proposer_id)

    async def reject(self, caller: Caller, change_id: UUID) -> None:
        async with self._as(caller) as conn:
            change = await self._open_change(conn, change_id)
            if caller.user_id != change.proposer_id:  # the proposer takes it back, no vote
                change.check_approver(caller)
                await self._decide(conn, caller, change, "reject")
            await conn.execute(
                text("UPDATE governance.change_request SET status = 'rejected' WHERE id = :c"),
                {"c": change_id},
            )

    async def history(
        self, caller: Caller, key: str, scope: str = "org", limit: int = 5
    ) -> Sequence[PolicyVersion]:
        async with self._as(caller) as conn:
            rows = await conn.execute(text(_HISTORY), {"k": key, "s": scope, "n": limit})
            return [_version(r) for r in rows]
