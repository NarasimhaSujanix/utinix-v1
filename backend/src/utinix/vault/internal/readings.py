"""Postgres adapters for Read Quality: the worker's store and the owners' review (0036).

`PostgresReadingStore` runs as `utinix_worker`, `PostgresReadingReview` as `utinix_api`. The
review opens each transaction under the caller's request context, so row-level security decides
what is visible and migration 0036's functions decide who may answer. Nothing here checks a role
in Python: the database is the authority (I-5).

Owner: Vault (Indra).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Final, cast, get_args

from sqlalchemy import RowMapping
from sqlalchemy import text as sql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.internal.held import as_caller
from utinix.vault.internal.ingestion import job_row, scoped
from utinix.vault.ports import (
    Caller,
    CollectionReading,
    DocumentReading,
    Reading,
    ReadingConcern,
    ReadingKind,
    ReadingProblem,
    RereadOutcome,
)

_INSUFFICIENT_PRIVILEGE: Final = "42501"
_KINDS: Final = frozenset(get_args(ReadingKind))
_PROBLEMS: Final = frozenset(get_args(ReadingProblem))
_OUTCOMES: Final = frozenset(get_args(RereadOutcome))

# One row per document: its newest job, the version in force, and the reading of what people
# search (see `DocumentReading`). A job without a family is a document of its own.
_DOCUMENTS: Final = """
WITH newest AS (
    SELECT DISTINCT ON (j.collection_id, coalesce(j.doc_family_id, j.id::text)) j.*
      FROM knowledge.ingestion_job j
     WHERE j.collection_id = coalesce(CAST(:c AS uuid), j.collection_id)
     ORDER BY j.collection_id, coalesce(j.doc_family_id, j.id::text), j.created_at DESC, j.id DESC
), documents AS (
    SELECT newest.*, d.title, o.display_name AS file_name, v.version_no,
           r.job_id AS reading_job, r.kind, r.pages, r.parts, r.clean, r.tables,
           r.tables_clean, r.scripts, r.concerns, r.accepted_at
      FROM newest
      LEFT JOIN storage.stored_object o ON o.id = newest.object_id
      LEFT JOIN knowledge.document d
        ON d.collection_id = newest.collection_id AND d.external_ref = newest.doc_family_id
      LEFT JOIN LATERAL (
            SELECT dv.id, dv.version_no FROM knowledge.document_version dv
             WHERE dv.document_id = d.id AND dv.status = 'effective' AND dv.valid @> now()
             ORDER BY dv.version_no DESC LIMIT 1) v ON true
      LEFT JOIN LATERAL (
            SELECT rr.* FROM knowledge.read_report rr
              JOIN knowledge.ingestion_job k ON k.id = rr.job_id
             WHERE (k.id = newest.id OR (k.collection_id = newest.collection_id
                                         AND k.doc_family_id = newest.doc_family_id))
               AND (v.id IS NULL OR (k.status = 'done' AND
                    coalesce(k.document_version_id, k.replaces_version) = v.id))
             ORDER BY k.created_at DESC, k.id DESC LIMIT 1) r ON true
)
"""
_COLLECTIONS: Final = """
SELECT c.id, c.name, count(x.id) AS documents,
       coalesce(sum(x.parts), 0) AS parts, coalesce(sum(x.clean), 0) AS clean,
       coalesce(sum(x.tables), 0) AS tables, coalesce(sum(x.tables_clean), 0) AS tables_clean,
       count(x.id) FILTER (
           WHERE x.accepted_at IS NULL AND jsonb_array_length(x.concerns) > 0) AS to_check
  FROM knowledge.collection c LEFT JOIN documents x ON x.collection_id = c.id
 WHERE c.status = 'active' GROUP BY c.id, c.name ORDER BY c.name, c.id
"""
_NEWEST_FIRST: Final = "SELECT * FROM documents ORDER BY created_at DESC, id DESC LIMIT :n"


class PostgresReadingStore:
    def __init__(self, engine: AsyncEngine, org_id: uuid.UUID) -> None:
        self._engine = engine
        self._org = org_id

    async def save(self, job_id: uuid.UUID, reading: Reading) -> None:
        async with scoped(self._engine, self._org) as conn:
            await conn.execute(
                sql(
                    "INSERT INTO knowledge.read_report (job_id, org_id, kind, pages, parts, "
                    "clean, tables, tables_clean, scripts, concerns) VALUES (:j, :o, :k, :pg, "
                    ":p, :c, :t, :tc, :s, CAST(:cs AS jsonb)) "
                    "ON CONFLICT (job_id) DO UPDATE SET kind = excluded.kind, "
                    "pages = excluded.pages, parts = excluded.parts, clean = excluded.clean, "
                    "tables = excluded.tables, tables_clean = excluded.tables_clean, "
                    "scripts = excluded.scripts, concerns = excluded.concerns, "
                    "created_at = now(), accepted_by = NULL, accepted_at = NULL"
                ),
                {
                    "j": job_id,
                    "o": self._org,
                    "k": reading.kind,
                    "pg": reading.pages,
                    "p": reading.parts,
                    "c": reading.clean,
                    "t": reading.tables,
                    "tc": reading.tables_clean,
                    "s": list(reading.scripts),
                    "cs": json.dumps(
                        [{"page": c.page, "problem": c.problem} for c in reading.concerns]
                    ),
                },
            )


def _concern(stored: dict[str, object]) -> ReadingConcern:
    problem = str(stored["problem"])
    if problem not in _PROBLEMS:
        raise ValueError(f"unknown reading problem {problem!r}")
    return ReadingConcern(cast("int | None", stored["page"]), cast("ReadingProblem", problem))


def _reading(m: RowMapping) -> Reading | None:
    if m["reading_job"] is None:
        return None
    kind = str(m["kind"])
    if kind not in _KINDS:
        raise ValueError(f"unknown reading kind {kind!r}")
    return Reading(
        kind=cast("ReadingKind", kind),
        pages=cast("int | None", m["pages"]),
        parts=int(cast("int", m["parts"])),
        clean=int(cast("int", m["clean"])),
        tables=int(cast("int", m["tables"])),
        tables_clean=int(cast("int", m["tables_clean"])),
        scripts=tuple(cast("list[str]", m["scripts"])),
        concerns=tuple(_concern(c) for c in cast("list[dict[str, object]]", m["concerns"])),
    )


def _document(m: RowMapping) -> DocumentReading:
    return DocumentReading(
        job=job_row(m),
        title=cast("str | None", m["title"]),
        file_name=cast("str | None", m["file_name"]),
        version_no=cast("int | None", m["version_no"]),
        in_force=m["version_no"] is not None,
        reading=_reading(m),
        reading_job=cast("uuid.UUID | None", m["reading_job"]),
        accepted_at=cast("datetime | None", m["accepted_at"]),
    )


class PostgresReadingReview:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def collections(self, caller: Caller) -> list[CollectionReading]:
        async with as_caller(self._engine, caller) as conn:
            rows = await conn.execute(sql(_DOCUMENTS + _COLLECTIONS), {"c": None})
            return [
                CollectionReading(
                    id=cast("uuid.UUID", m["id"]),
                    name=str(m["name"]),
                    documents=int(m["documents"]),
                    parts=int(m["parts"]),
                    clean=int(m["clean"]),
                    tables=int(m["tables"]),
                    tables_clean=int(m["tables_clean"]),
                    to_check=int(m["to_check"]),
                )
                for m in rows.mappings()
            ]

    async def documents(
        self, caller: Caller, collection_id: uuid.UUID, limit: int
    ) -> list[DocumentReading] | None:
        async with as_caller(self._engine, caller) as conn:
            known = await conn.execute(
                sql("SELECT 1 FROM knowledge.collection WHERE id = :c AND status = 'active'"),
                {"c": collection_id},
            )
            if known.first() is None:
                return None
            rows = await conn.execute(
                sql(_DOCUMENTS + _NEWEST_FIRST),
                {"c": collection_id, "n": max(1, min(limit, 500))},
            )
            return [_document(m) for m in rows.mappings()]

    async def accept(self, caller: Caller, job_id: uuid.UUID) -> bool:
        row = await self._answer(caller, "SELECT knowledge.accept_reading(:j) AS outcome", job_id)
        return row["outcome"] == "accepted"

    async def reread(
        self, caller: Caller, job_id: uuid.UUID
    ) -> tuple[RereadOutcome, uuid.UUID | None]:
        row = await self._answer(caller, "SELECT * FROM knowledge.reread_document(:j)", job_id)
        if row["outcome"] not in _OUTCOMES:
            raise ValueError(f"unknown re-read outcome {row['outcome']!r}")
        return cast("RereadOutcome", row["outcome"]), cast("uuid.UUID | None", row["new_job"])

    async def _answer(self, caller: Caller, statement: str, job_id: uuid.UUID) -> RowMapping:
        try:
            async with as_caller(self._engine, caller) as conn:
                return (await conn.execute(sql(statement), {"j": job_id})).mappings().one()
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) == _INSUFFICIENT_PRIVILEGE:
                raise PermissionError("only a knowledge owner or admin answers a reading") from None
            raise
