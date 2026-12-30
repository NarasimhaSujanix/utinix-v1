"""Postgres adapter for `CollectionAdmin`: knowledge collections for the admin console.

Runs as `utinix_api`. Every call opens its own transaction under the caller's request context
(organisation, user and roles from the verified session), so row-level security decides what is
visible and who may create (I-5). Nothing here checks the caller's role in Python: a caller
without a reader's role sees no rows, and an insert without a writer's role is refused by the
policy. The chosen knowledge owner's roles are the directory's, read in SQL.

The wizard's settings (migration 0034) are stored with the collection, and `intake` reads what
the API admits a file on. Leave-out patterns are the owner's settings, not document text, but
nothing here logs them either.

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
    COLLECTION_WRITERS,
    Caller,
    CollectionDetailRow,
    CollectionDocumentRow,
    CollectionDocumentState,
    CollectionIntake,
    CollectionNameTakenError,
    CollectionSettings,
    CollectionSummary,
    DepartmentInfo,
    EffectiveFromRule,
    GroupInfo,
    InvalidOwnerError,
    NewCollection,
    OwnerInfo,
    PersonalDataRule,
    PrivacyClass,
    ReadingProfile,
    UnknownDepartmentError,
    UnknownGroupsError,
    check_new_collection,
)

_INSUFFICIENT_PRIVILEGE: Final = "42501"  # also a row-level security refusal
_UNIQUE_VIOLATION: Final = "23505"
_FOREIGN_KEY_VIOLATION: Final = "23503"
_PRIVACY: Final = frozenset(get_args(PrivacyClass))
_STATES: Final = frozenset(get_args(CollectionDocumentState))
_PERSONAL_DATA: Final = frozenset(get_args(PersonalDataRule))
_PROFILES: Final = frozenset(get_args(ReadingProfile))
_EFFECTIVE_FROM: Final = frozenset(get_args(EffectiveFromRule))
_SETTINGS: Final = (
    "c.include_extensions, c.exclude_patterns, c.max_file_bytes, c.skip_duplicates, "
    "c.personal_data, c.reading_profile, c.effective_from_rule"
)

# `:id` NULL lists the active collections; set, it reads that one in any status.
_SUMMARIES: Final = sql(
    "SELECT c.id, c.name, c.privacy_class, c.owner_user_id, c.description, "  # noqa: S608 - constant fragments
    "c.default_audience, coalesce(u.display_name, '') AS owner_name, "
    "c.department_id, coalesce(dep.name, '') AS department_name, "
    f"{_SETTINGS}, "
    "(SELECT count(*) FROM knowledge.document d WHERE d.collection_id = c.id AND EXISTS ("
    "  SELECT 1 FROM knowledge.document_version v "
    "  WHERE v.document_id = d.id AND v.status <> 'draft')) AS documents, "
    "greatest(c.created_at, (SELECT max(j.created_at) FROM knowledge.ingestion_job j "
    "  WHERE j.collection_id = c.id)) AS last_activity, "
    "EXISTS (SELECT 1 FROM knowledge.ingestion_job j WHERE j.collection_id = c.id "
    "  AND j.status IN ('queued', 'running')) AS reading "
    "FROM knowledge.collection c "
    "LEFT JOIN identity.app_user u ON u.org_id = c.org_id AND u.id = c.owner_user_id "
    "LEFT JOIN identity.department dep ON dep.org_id = c.org_id AND dep.id = c.department_id "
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

_DEPARTMENTS: Final = sql(
    "SELECT id, name FROM identity.department WHERE org_id = ops.current_org() "
    "ORDER BY lower(name), id"
)

# An active user holding a writer's role that has not expired (the directory's roles, not the
# session's): who may own a collection.
_WRITER: Final = (
    "u.org_id = ops.current_org() AND u.status = 'active' AND EXISTS ("
    " SELECT 1 FROM identity.role_assignment r WHERE r.org_id = u.org_id AND r.user_id = u.id "
    " AND r.role = ANY(:roles) AND (r.expires_at IS NULL OR r.expires_at > now()))"
)
_OWNERS: Final = sql(
    "SELECT u.id, u.display_name, coalesce(d.name, '') AS department "  # noqa: S608 - constant fragments
    "FROM identity.app_user u "
    "LEFT JOIN identity.department d ON d.org_id = u.org_id AND d.id = u.department_id "
    f"WHERE {_WRITER} ORDER BY lower(u.display_name), u.id"
)
_OWNER_OK: Final = sql(
    f"SELECT 1 FROM identity.app_user u WHERE u.id = :u AND {_WRITER}"  # noqa: S608 - constant
)

# A file with the same bytes is in the collection when a job that did not end in a refusal
# holds an object with the same SHA-256 (another upload of the same bytes is another row).
_INTAKE: Final = sql(
    f"SELECT c.id, {_SETTINGS}, o.size_bytes, o.sniffed_mime, "  # noqa: S608 - constant fragments
    "EXISTS (SELECT 1 FROM knowledge.ingestion_job j "
    "  JOIN storage.stored_object jo ON jo.id = j.object_id "
    "  WHERE j.collection_id = c.id AND jo.sha256 = o.sha256 "
    "  AND j.status NOT IN ('failed', 'quarantined', 'rejected')) AS duplicate "
    "FROM knowledge.collection c "
    "JOIN storage.stored_object o ON o.org_id = c.org_id AND o.id = :obj "
    "AND o.deleted_at IS NULL "
    "WHERE c.org_id = ops.current_org() AND c.status = 'active' "
    "AND (c.id = :id OR (CAST(:id AS uuid) IS NULL AND c.name = :n))"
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
        department_id=cast("uuid.UUID | None", m["department_id"]),
        department_name=str(m["department_name"]),
    )


def _settings(m: RowMapping) -> CollectionSettings:
    personal, profile, effective = (
        str(m["personal_data"]),
        str(m["reading_profile"]),
        str(m["effective_from_rule"]),
    )
    if personal not in _PERSONAL_DATA or profile not in _PROFILES:
        raise ValueError("unknown personal-data rule or reading profile")
    if effective not in _EFFECTIVE_FROM:
        raise ValueError("unknown effective-date rule")
    size = cast("int | None", m["max_file_bytes"])
    return CollectionSettings(
        include_extensions=tuple(cast("list[str]", m["include_extensions"])),
        exclude_patterns=tuple(cast("list[str]", m["exclude_patterns"])),
        max_file_bytes=None if size is None else int(size),
        skip_duplicates=bool(m["skip_duplicates"]),
        personal_data=cast("PersonalDataRule", personal),
        reading_profile=cast("ReadingProfile", profile),
        effective_from_rule=cast("EffectiveFromRule", effective),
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
            settings=_settings(row),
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
            if code == _FOREIGN_KEY_VIOLATION:  # the department went away meanwhile
                raise UnknownDepartmentError("not this organisation's department") from None
            raise

    @staticmethod
    async def _check_refs(conn: AsyncConnection, caller: Caller, new: NewCollection) -> None:
        """The department and the chosen owner, both from this organisation's directory."""
        if new.department_id is not None:
            found = await conn.execute(
                sql(
                    "SELECT 1 FROM identity.department WHERE org_id = ops.current_org() AND id = :d"
                ),
                {"d": new.department_id},
            )
            if found.first() is None:
                raise UnknownDepartmentError("not this organisation's department")
        owner = new.owner_user_id
        if owner is not None and owner != caller.user_id:
            found = await conn.execute(_OWNER_OK, {"u": owner, "roles": sorted(COLLECTION_WRITERS)})
            if found.first() is None:
                raise InvalidOwnerError("not an active knowledge owner or platform admin")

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
        await PostgresCollectionAdmin._check_refs(conn, caller, new)
        owner = new.owner_user_id or caller.user_id
        settings = new.settings
        await conn.execute(
            sql(
                "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                "description, status, owner_user_id, default_audience, department_id, "
                "include_extensions, exclude_patterns, max_file_bytes, skip_duplicates, "
                "personal_data, reading_profile, effective_from_rule) "
                "VALUES (:id, ops.current_org(), :n, :p, :d, 'active', :u, :a, :dep, "
                ":ext, :exc, :max, :dup, :pii, :prof, :eff)"
            ),
            {
                "id": created,
                "n": new.name,
                "p": new.privacy_class,
                "d": new.description,
                "u": owner,
                "a": list(new.audience),
                "dep": new.department_id,
                "ext": list(settings.include_extensions),
                "exc": list(settings.exclude_patterns),
                "max": settings.max_file_bytes,
                "dup": settings.skip_duplicates,
                "pii": settings.personal_data,
                "prof": settings.reading_profile,
                "eff": settings.effective_from_rule,
            },
        )
        # Every collection takes uploads; connectors add rows of their own kind later.
        await conn.execute(
            sql(
                "INSERT INTO knowledge.collection_source (org_id, collection_id, kind) "
                "VALUES (ops.current_org(), :id, 'upload')"
            ),
            {"id": created},
        )
        # Ids, codes and counts: the name, the description and the patterns are not (I-1).
        payload = {
            "collection_id": str(created),
            "privacy_class": new.privacy_class,
            "group_count": len(new.audience),
            "actor_id": str(caller.user_id),
            "owner_id": str(owner),
            "department_id": None if new.department_id is None else str(new.department_id),
            "personal_data": settings.personal_data,
            "effective_from_rule": settings.effective_from_rule,
            "skip_duplicates": settings.skip_duplicates,
            "extension_count": len(settings.include_extensions),
            "pattern_count": len(settings.exclude_patterns),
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

    async def departments(self, caller: Caller) -> list[DepartmentInfo]:
        async with _as(self._engine, caller) as conn:
            rows = await conn.execute(_DEPARTMENTS)
            return [DepartmentInfo(id=cast("uuid.UUID", r.id), name=str(r.name)) for r in rows]

    async def owners(self, caller: Caller) -> list[OwnerInfo]:
        async with _as(self._engine, caller) as conn:
            rows = await conn.execute(_OWNERS, {"roles": sorted(COLLECTION_WRITERS)})
            return [
                OwnerInfo(
                    id=cast("uuid.UUID", r.id),
                    name=str(r.display_name),
                    department=str(r.department),
                )
                for r in rows
            ]

    async def intake(
        self, caller: Caller, collection_ref: str, object_id: uuid.UUID
    ) -> CollectionIntake | None:
        try:
            by_id: uuid.UUID | None = uuid.UUID(collection_ref)
        except ValueError:
            by_id = None
        async with _as(self._engine, caller) as conn:
            row = (
                (await conn.execute(_INTAKE, {"id": by_id, "n": collection_ref, "obj": object_id}))
                .mappings()
                .first()
            )
        if row is None:
            return None
        return CollectionIntake(
            collection_id=cast("uuid.UUID", row["id"]),
            settings=_settings(row),
            size_bytes=int(cast("int", row["size_bytes"])),
            media_type=str(row["sniffed_mime"]),
            duplicate=bool(row["duplicate"]),
        )
