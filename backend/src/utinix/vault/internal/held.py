"""Postgres adapter for `HeldReview`: an owner's decision on a held ingestion (ADR 0032).

Runs as `utinix_api`. Every call opens its own transaction under the caller's request context
(organisation, user and roles from the verified session), so row-level security decides what is
visible and migration 0022's functions decide who may accept or reject. Nothing here checks a
role in Python: the database is the authority (I-5).

Owner: Vault (Indra).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Final, Literal, cast, get_args
from uuid import UUID

from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.ingestion import job_row
from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import Caller, IngestionJobRow, ReviewOutcome

_OUTCOMES: Final = frozenset(get_args(ReviewOutcome))
_INSUFFICIENT_PRIVILEGE: Final = "42501"
_Decision = Literal["accept", "reject"]
_DECIDE: Final[dict[_Decision, str]] = {
    "accept": "SELECT knowledge.accept_held_ingestion(:j)",
    "reject": "SELECT knowledge.reject_held_ingestion(:j)",
}


@asynccontextmanager
async def as_caller(engine: AsyncEngine, caller: Caller) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():
        async with engine.begin() as conn:
            await conn.execute(
                sql("SELECT ops.set_request_context(:o, :u, :g, :r)"),
                {
                    "o": caller.org_id,
                    "u": caller.user_id,
                    "g": sorted(caller.groups),
                    "r": sorted(caller.roles),
                },
            )
            yield conn


class PostgresHeldReview:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def held(self, caller: Caller, limit: int) -> list[IngestionJobRow]:
        async with as_caller(self._engine, caller) as conn:
            rows = await conn.execute(
                sql(
                    "SELECT * FROM knowledge.ingestion_job WHERE status = 'held' "
                    "ORDER BY finished_at DESC, id DESC LIMIT :n"  # a held job has finished
                ),
                {"n": max(1, min(limit, 500))},
            )
            return [job_row(r) for r in rows.mappings()]

    async def get(self, caller: Caller, job_id: UUID) -> IngestionJobRow | None:
        async with as_caller(self._engine, caller) as conn:
            row = (
                (
                    await conn.execute(
                        sql("SELECT * FROM knowledge.ingestion_job WHERE id = :j"), {"j": job_id}
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else job_row(row)

    async def accept(self, caller: Caller, job_id: UUID) -> ReviewOutcome:
        return await self._decide(caller, job_id, "accept")

    async def reject(self, caller: Caller, job_id: UUID) -> ReviewOutcome:
        return await self._decide(caller, job_id, "reject")

    async def _decide(self, caller: Caller, job_id: UUID, decision: _Decision) -> ReviewOutcome:
        try:
            async with as_caller(self._engine, caller) as conn:
                outcome = (await conn.execute(sql(_DECIDE[decision]), {"j": job_id})).scalar_one()
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) == _INSUFFICIENT_PRIVILEGE:
                # The function refused the caller (no knowledge owner role, or no user).
                raise PermissionError("only a knowledge owner decides a held ingestion") from None
            raise
        if outcome not in _OUTCOMES:
            raise ValueError(f"unknown review outcome {outcome!r}")
        return cast("ReviewOutcome", outcome)
