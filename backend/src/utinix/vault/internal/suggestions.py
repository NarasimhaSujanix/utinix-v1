"""Postgres adapter for `KnowledgeSuggestions`: files sent in for a collection (0037, ADR 0042).

Runs as `utinix_api`. Every call sets the caller's request context; migration 0037's functions
and policy decide who may send, see and approve. Nothing here checks a role in Python (I-5), and
nothing here logs a file name or a reason (I-1).

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Final, Literal, cast, get_args

from sqlalchemy import RowMapping
from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    SUGGESTION_REJECTED_SHOWN,
    SUGGESTIONS_SHOWN_MAX,
    BlockedFileError,
    Caller,
    NewSuggestion,
    Suggestion,
    SuggestionOutcome,
    TooManySuggestionsError,
)

_OUTCOMES: Final = frozenset(get_args(SuggestionOutcome))
_INSUFFICIENT_PRIVILEGE: Final = "42501"

_VISIBLE: Final = sql(
    "SELECT s.id, s.collection_id, s.object_id, s.file_name, s.source_ext, s.reason, "
    "s.suggested_by, coalesce(u.display_name, '') AS sender, s.created_at, s.status, "
    "s.suggested_by = ops.current_user_id() AS mine, "
    "(EXISTS (SELECT 1 FROM knowledge.document d "
    "  JOIN knowledge.document_version v ON v.document_id = d.id "
    "  WHERE d.org_id = s.org_id AND d.collection_id = s.collection_id "
    "  AND d.external_ref = s.doc_family_id AND v.status = 'effective' "
    "  AND v.valid @> now()) "
    # Or it will by then: the same name waits too, or is approved and being read.
    " OR EXISTS (SELECT 1 FROM knowledge.suggestion o WHERE o.collection_id = s.collection_id "
    "  AND o.doc_family_id = s.doc_family_id AND o.status = 'waiting' AND o.id <> s.id) "
    " OR EXISTS (SELECT 1 FROM knowledge.ingestion_job j WHERE j.collection_id = s.collection_id "
    "  AND j.doc_family_id = s.doc_family_id AND j.status IN ('queued', 'running', 'held')) "
    ") AS replaces "
    "FROM knowledge.suggestion s "
    "LEFT JOIN identity.app_user u ON u.org_id = s.org_id AND u.id = s.suggested_by "
    "WHERE (s.status = 'waiting' OR (s.status = 'rejected' "
    "  AND s.suggested_by = ops.current_user_id() "
    "  AND s.decided_at > now() - CAST(:d AS interval))) "
    "AND (CAST(:c AS uuid) IS NULL OR s.collection_id = :c) "
    "AND (CAST(:s AS uuid) IS NULL OR s.id = :s) "
    "ORDER BY s.created_at, s.id LIMIT :n"
)

_WAITING: Final = sql("SELECT knowledge.waiting_suggestions()")


@asynccontextmanager
async def _as(engine: AsyncEngine, caller: Caller) -> AsyncGenerator[AsyncConnection]:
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


def _suggestion(m: RowMapping) -> Suggestion:
    return Suggestion(
        id=cast("uuid.UUID", m["id"]),
        collection_id=cast("uuid.UUID", m["collection_id"]),
        object_id=cast("uuid.UUID", m["object_id"]),
        file_name=str(m["file_name"]),
        source_ext=cast("str | None", m["source_ext"]),
        reason=cast("str | None", m["reason"]),
        sent_by=cast("uuid.UUID", m["suggested_by"]),
        sent_by_name=str(m["sender"]),
        sent_at=cast("datetime", m["created_at"]),
        status=cast("Literal['waiting', 'rejected']", m["status"]),
        mine=bool(m["mine"]),
        replaces=bool(m["replaces"]),
    )


class PostgresKnowledgeSuggestions:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def suggest(self, caller: Caller, new: NewSuggestion) -> uuid.UUID | None:
        async with _as(self._engine, caller) as conn:
            row = (
                (
                    await conn.execute(
                        sql(
                            "SELECT outcome, suggestion FROM knowledge.suggest_document("
                            ":c, :obj, :fam, :ext, :name, :why, :max)"
                        ),
                        {
                            "c": new.collection_id,
                            "obj": new.object_id,
                            "fam": new.doc_family_id,
                            "ext": new.source_ext,
                            "name": new.file_name.value,
                            "why": None if new.reason is None else new.reason.value,
                            "max": new.max_attempts,
                        },
                    )
                )
                .mappings()
                .one()
            )
        if row["outcome"] == "too_many":
            raise TooManySuggestionsError
        if row["outcome"] == "blocked":
            raise BlockedFileError
        return cast("uuid.UUID | None", row["suggestion"])

    async def waiting(self, caller: Caller) -> int:
        async with _as(self._engine, caller) as conn:
            return int((await conn.execute(_WAITING)).scalar_one())

    async def visible(
        self, caller: Caller, collection_id: uuid.UUID | None = None
    ) -> list[Suggestion]:
        return await self._visible(caller, collection_id, None)

    async def one(
        self, caller: Caller, collection_id: uuid.UUID, suggestion_id: uuid.UUID
    ) -> Suggestion | None:
        return next(iter(await self._visible(caller, collection_id, suggestion_id)), None)

    async def _visible(
        self, caller: Caller, collection_id: uuid.UUID | None, suggestion_id: uuid.UUID | None
    ) -> list[Suggestion]:
        given = {"c": collection_id, "s": suggestion_id}
        async with _as(self._engine, caller) as conn:
            rows = await conn.execute(
                _VISIBLE, {**given, "d": SUGGESTION_REJECTED_SHOWN, "n": SUGGESTIONS_SHOWN_MAX}
            )
            return [_suggestion(m) for m in rows.mappings()]

    async def decide(
        self,
        caller: Caller,
        collection_id: uuid.UUID,
        suggestion_id: uuid.UUID,
        *,
        approve: bool,
        effective_from: date | None = None,
    ) -> SuggestionOutcome:
        try:
            async with _as(self._engine, caller) as conn:
                outcome = (
                    await conn.execute(
                        sql("SELECT knowledge.decide_suggestion(:c, :s, :a, :f)"),
                        {
                            "c": collection_id,
                            "s": suggestion_id,
                            "a": approve,
                            "f": effective_from,
                        },
                    )
                ).scalar_one()
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) == _INSUFFICIENT_PRIVILEGE:
                raise PermissionError("only a knowledge owner decides a suggestion") from None
            raise
        if outcome not in _OUTCOMES:
            raise ValueError(f"unknown suggestion outcome {outcome!r}")
        return cast("SuggestionOutcome", outcome)
