"""Postgres adapter for `KnowledgeReader`: the collections an employee may read in chat.

Runs as `utinix_api`. Every call opens its own transaction under the caller's organisation and
groups from the verified session (I-2), and row-level security decides what is visible (I-5):
migration 0029 lets a session read an active collection whose `default_audience` overlaps its
groups, that collection's documents, and their effective versions. The context carries no
roles, so an admin's roles give no extra reach here; the queries also state the audience test,
so a later policy cannot widen this list by accident. No groups, no rows (fail closed).

Collection names and document titles are user text: nothing here logs them (I-1).

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Final, cast, get_args

from sqlalchemy import RowMapping
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    KNOWLEDGE_DOCUMENTS_MAX,
    Caller,
    PrivacyClass,
    PublishedDocument,
    ReadableCollection,
)

_PRIVACY: Final = frozenset(get_args(PrivacyClass))

# `:id` NULL lists every readable collection; set, it reads that one.
_COLLECTIONS: Final = sql(
    "WITH live AS ("
    " SELECT DISTINCT ON (v.document_id) d.collection_id, v.created_at "
    " FROM knowledge.document_version v JOIN knowledge.document d ON d.id = v.document_id "
    " WHERE v.status = 'effective' AND v.valid @> now() "  # in force now
    " ORDER BY v.document_id, v.version_no DESC"
    ") "
    "SELECT c.id, c.name, c.privacy_class, c.owner_user_id, "
    "coalesce(u.display_name, '') AS owner_name, "
    "(SELECT count(*) FROM live WHERE live.collection_id = c.id) AS documents, "
    "greatest(c.created_at, (SELECT max(live.created_at) FROM live "
    "  WHERE live.collection_id = c.id)) AS updated_at "
    "FROM knowledge.collection c "
    "LEFT JOIN identity.app_user u ON u.org_id = c.org_id AND u.id = c.owner_user_id "
    "WHERE c.org_id = ops.current_org() AND c.status = 'active' "
    "AND c.default_audience && ops.current_groups() "
    "AND (CAST(:id AS uuid) IS NULL OR c.id = :id) "
    "ORDER BY lower(c.name), c.id"
)

_DOCUMENTS: Final = sql(
    "SELECT id, title, version_no, effective_from, page_count, published_at FROM ("
    " SELECT DISTINCT ON (d.id) d.id, d.title, v.version_no, "
    "  lower(v.valid) AS effective_from, v.page_count, v.created_at AS published_at "
    " FROM knowledge.document d "
    " JOIN knowledge.document_version v ON v.document_id = d.id "
    "  AND v.status = 'effective' AND v.valid @> now() "
    " WHERE d.collection_id = :c "
    " ORDER BY d.id, v.version_no DESC"
    ") published ORDER BY published_at DESC, id DESC LIMIT :n"
)


@asynccontextmanager
async def _as(engine: AsyncEngine, caller: Caller) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():
        async with engine.begin() as conn:
            # Groups, no roles: in chat the audience alone decides (I-5).
            await conn.execute(
                sql("SELECT ops.set_request_context(:o, :u, :g, '{}')"),
                {"o": caller.org_id, "u": caller.user_id, "g": sorted(caller.groups)},
            )
            yield conn


def _collection(m: RowMapping) -> ReadableCollection:
    privacy = str(m["privacy_class"])
    if privacy not in _PRIVACY:
        raise ValueError(f"unknown privacy class {privacy!r}")
    return ReadableCollection(
        id=cast("uuid.UUID", m["id"]),
        name=str(m["name"]),
        privacy_class=cast("PrivacyClass", privacy),
        owner_user_id=cast("uuid.UUID | None", m["owner_user_id"]),
        owner_name=str(m["owner_name"]),
        documents=int(cast("int", m["documents"])),
        updated_at=cast("datetime", m["updated_at"]),
    )


def _document(m: RowMapping) -> PublishedDocument:
    return PublishedDocument(
        id=cast("uuid.UUID", m["id"]),
        title=str(m["title"]),
        version_no=int(cast("int", m["version_no"])),
        effective_from=cast("datetime", m["effective_from"]),
        page_count=cast("int | None", m["page_count"]),
        published_at=cast("datetime", m["published_at"]),
    )


async def _found(conn: AsyncConnection, collection_id: uuid.UUID | None) -> list[RowMapping]:
    return list((await conn.execute(_COLLECTIONS, {"id": collection_id})).mappings())


class PostgresKnowledgeReader:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def collections(self, caller: Caller) -> list[ReadableCollection]:
        if not caller.groups:
            return []
        async with _as(self._engine, caller) as conn:
            return [_collection(row) for row in await _found(conn, None)]

    async def collection(
        self, caller: Caller, collection_id: uuid.UUID
    ) -> ReadableCollection | None:
        if not caller.groups:
            return None
        async with _as(self._engine, caller) as conn:
            found = await _found(conn, collection_id)
        return _collection(found[0]) if found else None

    async def documents(
        self, caller: Caller, collection_id: uuid.UUID
    ) -> list[PublishedDocument] | None:
        if not caller.groups:
            return None
        async with _as(self._engine, caller) as conn:
            if not await _found(conn, collection_id):
                return None
            rows = await conn.execute(
                _DOCUMENTS, {"c": collection_id, "n": KNOWLEDGE_DOCUMENTS_MAX}
            )
            return [_document(row) for row in rows.mappings()]
