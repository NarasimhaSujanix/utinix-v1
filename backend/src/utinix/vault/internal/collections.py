"""Postgres adapter for `CollectionAdmin`: knowledge collections for the admin console.

Runs as `utinix_api`. Every call opens its own transaction under the caller's request context
(organisation, user and roles from the verified session), so row-level security decides what is
visible and who may create (I-5). Nothing here checks a role in Python: a caller without a
reader's role sees no rows, and an insert without a writer's role is refused by the policy.

Owner: Vault (Indra).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Final, cast, get_args

from sqlalchemy import RowMapping
from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    COLLECTION_DOCUMENTS_MAX,
    Caller,
    CollectionDetailRow,
    CollectionDocumentRow,
    CollectionDocumentState,
    CollectionNameTakenError,
    CollectionSummary,
    GroupInfo,
    NewCollection,
    PrivacyClass,
    UnknownGroupsError,
    check_new_collection,
)

_INSUFFICIENT_PRIVILEGE: Final = "42501"  # also a row-level security refusal
_UNIQUE_VIOLATION: Final = "23505"
_PRIVACY: Final = frozenset(get_args(PrivacyClass))
_STATES: Final = frozenset(get_args(CollectionDocumentState))

# `:id` NULL lists the active collections; set, it reads that one in any status.
_SUMMARIES: Final = sql(
    "SELECT c.id, c.name, c.privacy_class, c.owner_user_id, c.description, "
    "c.default_audience, coalesce(u.display_name, '') AS owner_name, "
    "(SELECT count(*) FROM knowledge.document d WHERE d.collection_id = c.id AND EXISTS ("
    "  SELECT 1 FROM knowledge.document_version v "
    "  WHERE v.document_id = d.id AND v.status <> 'draft')) AS documents, "
    "greatest(c.created_at, (SELECT max(j.created_at) FROM knowledge.ingestion_job j "
    "  WHERE j.collection_id = c.id)) AS last_activity, "
    "EXISTS (SELECT 1 FROM knowledge.ingestion_job j WHERE j.collection_id = c.id "
    "  AND j.status IN ('queued', 'running')) AS reading "
    "FROM knowledge.collection c "
    "LEFT JOIN identity.app_user u ON u.org_id = c.org_id AND u.id = c.owner_user_id "
    "WHERE c.org_id = ops.current_org() "
    "AND (c.id = :id OR (CAST(:id AS uuid) IS NULL AND c.status = 'active')) "
    "ORDER BY c.created_at DESC, c.id"
)

# A published document shows its version in force now, else its newest non-draft one. A job
# shows while it has no document yet, and always while it is held (its draft is not published,
# so the document part leaves a document with only drafts out). Days are India's calendar.
_DOCUMENTS: Final = sql(
    "SELECT name, source_ext, version_no, state, effective_from, page_count, failure_code, at "
    "FROM ("
    " SELECT DISTINCT ON (d.id) d.title AS name, src.source_ext, v.version_no, "
    "  CASE WHEN v.status = 'effective' AND v.valid @> now() THEN 'live' "
    "       WHEN v.status = 'effective' AND lower(v.valid) > now() THEN 'scheduled' "
    "       ELSE 'retired' END AS state, "
    "  CAST(lower(v.valid) AT TIME ZONE 'Asia/Kolkata' AS date) AS effective_from, "
    "  v.page_count, CAST(NULL AS text) AS failure_code, v.created_at AS at "
    " FROM knowledge.document d "
    " JOIN knowledge.document_version v ON v.document_id = d.id AND v.status <> 'draft' "
    " LEFT JOIN LATERAL (SELECT j.source_ext FROM knowledge.ingestion_job j "
    "   WHERE j.document_version_id = v.id ORDER BY j.created_at DESC LIMIT 1) src ON true "
    " WHERE d.collection_id = :c "
    " ORDER BY d.id, (v.status = 'effective' AND v.valid @> now()) DESC, v.version_no DESC"
    ") published "
    "UNION ALL "
    "SELECT coalesce(d.title, o.display_name, '') AS name, j.source_ext, v.version_no, "
    " CASE j.status WHEN 'held' THEN 'held' WHEN 'quarantined' THEN 'quarantined' "
    "   WHEN 'failed' THEN 'failed' ELSE 'processing' END AS state, "
    " j.effective_from, v.page_count, "
    " CASE WHEN j.status IN ('held', 'quarantined', 'failed') "
    "   THEN coalesce(j.error_code, j.failure_detail) END AS failure_code, "
    " j.created_at AS at "
    "FROM knowledge.ingestion_job j "
    "LEFT JOIN knowledge.document d ON d.id = j.document_id "
    "LEFT JOIN knowledge.document_version v ON v.id = j.document_version_id "
    "LEFT JOIN storage.stored_object o ON o.id = j.object_id "
    "WHERE j.collection_id = :c AND (j.status = 'held' "
    " OR (j.document_id IS NULL AND j.status IN ('queued', 'running', 'quarantined', 'failed'))) "
    "ORDER BY at DESC LIMIT :n"
)

_GROUPS: Final = sql(
    "SELECT g.name, count(m.user_id) AS members FROM identity.user_group g "
    "LEFT JOIN identity.group_member m ON m.org_id = g.org_id AND m.group_id = g.id "
    "WHERE g.org_id = ops.current_org() GROUP BY g.id, g.name ORDER BY g.name"
)


@asynccontextmanager
async def _as(engine: AsyncEngine, caller: Caller) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():
        async with engine.begin() as conn:
            await conn.execute(
                sql("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
                {"o": caller.org_id, "u": caller.user_id, "r": sorted(caller.roles)},
            )
            yield conn


def _summary(m: RowMapping) -> CollectionSummary:
    privacy = str(m["privacy_class"])
    if privacy not in _PRIVACY:
        raise ValueError(f"unknown privacy class {privacy!r}")
    return CollectionSummary(
        id=cast("uuid.UUID", m["id"]),
        name=str(m["name"]),
        privacy_class=cast("PrivacyClass", privacy),
        owner_user_id=cast("uuid.UUID | None", m["owner_user_id"]),
        owner_name=str(m["owner_name"]),
        documents=int(cast("int", m["documents"])),
        last_activity=cast("datetime", m["last_activity"]),
        reading=bool(m["reading"]),
    )


def _document(m: RowMapping) -> CollectionDocumentRow:
    state = str(m["state"])
    if state not in _STATES:
        raise ValueError(f"unknown document state {state!r}")
    return CollectionDocumentRow(
        name=str(m["name"]),
        source_ext=cast("str | None", m["source_ext"]),
        version_no=cast("int | None", m["version_no"]),
        state=cast("CollectionDocumentState", state),
        effective_from=cast("date | None", m["effective_from"]),
        page_count=cast("int | None", m["page_count"]),
        failure_code=cast("str | None", m["failure_code"]),
        at=cast("datetime", m["at"]),
    )


async def _summaries(conn: AsyncConnection, collection_id: uuid.UUID | None) -> list[RowMapping]:
    return list((await conn.execute(_SUMMARIES, {"id": collection_id})).mappings())


class PostgresCollectionAdmin:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def collections(self, caller: Caller) -> list[CollectionSummary]:
        async with _as(self._engine, caller) as conn:
            return [_summary(row) for row in await _summaries(conn, None)]

    async def collection(
        self, caller: Caller, collection_id: uuid.UUID
    ) -> CollectionDetailRow | None:
        async with _as(self._engine, caller) as conn:
            found = await _summaries(conn, collection_id)
            if not found:
                return None
            rows = await conn.execute(
                _DOCUMENTS, {"c": collection_id, "n": COLLECTION_DOCUMENTS_MAX}
            )
            documents = tuple(_document(row) for row in rows.mappings())
        row = found[0]
        return CollectionDetailRow(
            summary=_summary(row),
            description=str(row["description"] or ""),
            audience=tuple(cast("list[str]", row["default_audience"])),
            documents=documents,
        )

    async def create(self, caller: Caller, new: NewCollection) -> CollectionSummary:
        check_new_collection(new)
        if caller.user_id is None:
            raise PermissionError("a collection is created by a person")
        created = uuid.uuid4()
        try:
            async with _as(self._engine, caller) as conn:
                await self._insert(conn, caller, created, new)
                return _summary((await _summaries(conn, created))[0])
        except DBAPIError as error:
            code = getattr(error.orig, "sqlstate", None)
            if code == _INSUFFICIENT_PRIVILEGE:
                raise PermissionError("creating a collection needs a writer's role") from None
            if code == _UNIQUE_VIOLATION:  # the same name, exactly, won a race
                raise CollectionNameTakenError("the name is taken") from None
            raise

    @staticmethod
    async def _insert(
        conn: AsyncConnection, caller: Caller, created: uuid.UUID, new: NewCollection
    ) -> None:
        # Names are unique per organisation in any case; the unique constraint is exact, so
        # two creates are serialised per organisation and the comparison is made here.
        await conn.execute(
            sql("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"knowledge.collection.name:{caller.org_id}"},
        )
        taken = await conn.execute(
            sql(
                "SELECT 1 FROM knowledge.collection WHERE org_id = ops.current_org() "
                "AND lower(name) = lower(:n)"
            ),
            {"n": new.name},
        )
        if taken.first() is not None:
            raise CollectionNameTakenError("the name is taken")
        known = await conn.execute(
            sql(
                "SELECT count(*) FROM identity.user_group "
                "WHERE org_id = ops.current_org() AND name = ANY(:g)"
            ),
            {"g": list(new.audience)},
        )
        missing = len(new.audience) - int(known.scalar_one())
        if missing:
            raise UnknownGroupsError(missing)
        await conn.execute(
            sql(
                "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                "description, status, owner_user_id, default_audience) "
                "VALUES (:id, ops.current_org(), :n, :p, :d, 'active', :u, :a)"
            ),
            {
                "id": created,
                "n": new.name,
                "p": new.privacy_class,
                "d": new.description,
                "u": caller.user_id,
                "a": list(new.audience),
            },
        )
        # Ids, codes and a count: the name and the description are user text (I-1).
        payload = {
            "collection_id": str(created),
            "privacy_class": new.privacy_class,
            "group_count": len(new.audience),
            "actor_id": str(caller.user_id),
        }
        await conn.execute(
            sql(
                "INSERT INTO ops.outbox (org_id, topic, payload) "
                "VALUES (ops.current_org(), 'audit.collection_created', CAST(:p AS jsonb))"
            ),
            {"p": json.dumps(payload, sort_keys=True)},
        )

    async def groups(self, caller: Caller) -> list[GroupInfo]:
        async with _as(self._engine, caller) as conn:
            rows = await conn.execute(_GROUPS)
            return [GroupInfo(name=str(r.name), members=int(r.members)) for r in rows]
