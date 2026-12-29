"""Postgres adapter for `KnowledgeReader`: an employee's collections and files (0032, #167).

Runs as `utinix_api`. Migration 0032's functions take the organisation and the groups from the
request context and decide what is listed; nothing here filters in Python (I-5).

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import cast

from sqlalchemy import RowMapping
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.held import as_caller
from utinix.vault.internal.readings import reading_row
from utinix.vault.ports import Caller, ReadableCollection, ReadableDocument


async def _collections(
    conn: AsyncConnection, collection_id: uuid.UUID | None
) -> list[ReadableCollection]:
    rows = await conn.execute(
        sql("SELECT * FROM knowledge.readable_collections(:c) ORDER BY lower(name), id"),
        {"c": collection_id},
    )
    return [
        ReadableCollection(
            id=cast("uuid.UUID", m["id"]),
            name=str(m["name"]),
            owned=bool(m["owned"]),
            documents=int(m["documents"]),
            parts=int(m["parts"]),
            clean=int(m["clean"]),
            tables=int(m["tables"]),
            tables_clean=int(m["tables_clean"]),
        )
        for m in rows.mappings()
    ]


def _document(m: RowMapping) -> ReadableDocument:
    return ReadableDocument(
        id=cast("uuid.UUID", m["document_id"]),
        name=str(m["name"]),
        source_ext=cast("str | None", m["source_ext"]),
        version_no=int(m["version_no"]),
        effective_from=cast("datetime | None", m["effective_from"]),
        reading=reading_row(m),
        accepted=m["accepted_at"] is not None,
    )


class PostgresKnowledgeReader:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def collections(self, caller: Caller) -> list[ReadableCollection]:
        async with as_caller(self._engine, caller) as conn:
            return await _collections(conn, None)

    async def collection(
        self, caller: Caller, collection_id: uuid.UUID, limit: int
    ) -> tuple[ReadableCollection, list[ReadableDocument]] | None:
        async with as_caller(self._engine, caller) as conn:
            found = await _collections(conn, collection_id)
            if not found:
                return None
            rows = await conn.execute(
                sql(
                    "SELECT * FROM knowledge.readable_documents(:c) "
                    "ORDER BY lower(name), document_id LIMIT :n"
                ),
                {"c": collection_id, "n": max(1, min(limit, 500))},
            )
            return found[0], [_document(m) for m in rows.mappings()]
