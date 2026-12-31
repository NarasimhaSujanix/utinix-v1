"""Postgres adapters for Lens ingestion: the job queue, knowledge intake and the object store.

Every call opens its own transaction and sets `app.org_id` (and, for the API, the roles the
admin policies check) with `set_config(..., true)`, so the settings end with the transaction and
cannot leak into a pooled connection. Row-level security does the rest: a queue built for one
organisation cannot see another's jobs even if a query forgot its WHERE.

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Final, cast, get_args

from sqlalchemy import RowMapping
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    SCAN_TIMEOUT,
    CollectionRef,
    HeldDecision,
    IdempotencyKeyReusedError,
    IngestionJobRow,
    IngestionStatus,
    NewChunk,
    NewIngestionJob,
    PrivacyClass,
    check_new_job,
    held_findings_from_json,
)

_STATUSES: Final = frozenset(get_args(IngestionStatus))
_DECISIONS: Final = frozenset(get_args(HeldDecision))
_PRIVACY: Final = frozenset(get_args(PrivacyClass))


@asynccontextmanager
async def scoped(
    engine: AsyncEngine, org_id: uuid.UUID, roles: Sequence[str] = ()
) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():  # a database outage is retryable, not a bad row
        async with engine.begin() as conn:
            await conn.execute(
                sql(
                    "SELECT set_config('app.org_id', :o, true), "
                    "set_config('app.user_roles', :r, true)"
                ),
                {"o": str(org_id), "r": ",".join(roles)},
            )
            yield conn


def job_row(m: RowMapping) -> IngestionJobRow:
    """One `knowledge.ingestion_job` row. An unknown status or decision is a schema drift."""
    status = str(m["status"])
    if status not in _STATUSES:
        raise ValueError(f"unknown ingestion status {status!r}")
    decision = cast("str | None", m["decision"])
    if decision is not None and decision not in _DECISIONS:
        raise ValueError(f"unknown held decision {decision!r}")
    return IngestionJobRow(
        id=cast("uuid.UUID", m["id"]),
        collection_id=cast("uuid.UUID | None", m["collection_id"]),
        object_id=cast("uuid.UUID", m["object_id"]),
        status=cast("IngestionStatus", status),
        attempts=int(cast("int", m["attempts"])),
        idempotency_key=cast("str | None", m["idempotency_key"]),
        request_fingerprint=cast("str | None", m["request_fingerprint"]),
        doc_family_id=cast("str | None", m["doc_family_id"]),
        source_ext=cast("str | None", m["source_ext"]),
        effective_from=cast("date | None", m["effective_from"]),
        effective_to=cast("date | None", m["effective_to"]),
        error_code=cast("str | None", m["error_code"]),
        failure_detail=cast("str | None", m["failure_detail"]),
        failure_retryable=cast("bool | None", m["failure_retryable"]),
        chunk_count=cast("int | None", m["chunk_count"]),
        document_id=cast("uuid.UUID | None", m["document_id"]),
        document_version_id=cast("uuid.UUID | None", m["document_version_id"]),
        findings=held_findings_from_json(m["findings"]),
        decision=cast("HeldDecision | None", decision),
        decided_at=cast("datetime | None", m["decided_at"]),
        replaces_version=cast("uuid.UUID | None", m["replaces_version"]),
    )


def _other_request(existing: IngestionJobRow, job: NewIngestionJob) -> bool:
    """A stored job made from a different request body. Rows from before fingerprints were
    recorded carry none and are trusted, as before."""
    return existing.request_fingerprint not in {None, job.request_fingerprint}


class PostgresIngestionQueue:
    """`IngestionQueue` over `knowledge.ingestion_job` and its claim/finish functions.

    `roles` are the caller's roles for the admin policies (the API passes a knowledge owner's);
    the worker passes none, its policy checks only the organisation.
    """

    def __init__(self, engine: AsyncEngine, org_id: uuid.UUID, roles: Sequence[str] = ()) -> None:
        self._engine = engine
        self._org = org_id
        self._roles = tuple(roles)

    def _session(self) -> AbstractAsyncContextManager[AsyncConnection]:
        return scoped(self._engine, self._org, self._roles)

    async def create(self, job: NewIngestionJob) -> IngestionJobRow:
        check_new_job(job)
        async with self._session() as conn:
            result = await conn.execute(
                sql(
                    "INSERT INTO knowledge.ingestion_job (org_id, collection_id, object_id, "
                    "idempotency_key, request_fingerprint, doc_family_id, source_ext, "
                    "effective_from, effective_to, max_attempts) VALUES (:o, :c, :obj, :k, "
                    ":fp, :fam, :ext, :ef, :et, :max) ON CONFLICT (org_id, idempotency_key) "
                    "WHERE idempotency_key IS NOT NULL DO NOTHING RETURNING *"
                ),
                {
                    "o": self._org,
                    "c": job.collection_id,
                    "obj": job.object_id,
                    "k": job.idempotency_key,
                    "fp": job.request_fingerprint,
                    "fam": job.doc_family_id,
                    "ext": job.source_ext,
                    "ef": job.effective_from,
                    "et": job.effective_to,
                    "max": job.max_attempts,
                },
            )
            inserted = result.mappings().first()
            if inserted is not None:
                return job_row(inserted)
        existing = await self.find_by_key(job.idempotency_key)
        if existing is None:  # pragma: no cover - the conflicting row cannot vanish (no DELETE)
            raise LookupError("idempotency conflict without a visible job")
        if _other_request(existing, job):
            raise IdempotencyKeyReusedError("idempotency key already used for another request")
        return existing

    async def get(self, job_id: uuid.UUID) -> IngestionJobRow | None:
        async with self._session() as conn:
            row = (
                (
                    await conn.execute(
                        sql("SELECT * FROM knowledge.ingestion_job WHERE id = :j"),
                        {"j": job_id},
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else job_row(row)

    async def find_by_key(self, idempotency_key: str) -> IngestionJobRow | None:
        async with self._session() as conn:
            row = (
                (
                    await conn.execute(
                        sql(
                            "SELECT * FROM knowledge.ingestion_job "
                            "WHERE org_id = :o AND idempotency_key = :k"
                        ),
                        {"o": self._org, "k": idempotency_key},
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else job_row(row)

    async def claim(self, worker: str) -> IngestionJobRow | None:
        async with self._session() as conn:
            row = (
                (
                    await conn.execute(
                        sql("SELECT * FROM knowledge.claim_ingestion_job(:w)"),
                        {"w": worker},
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else job_row(row)

    async def heartbeat(self, job_id: uuid.UUID, worker: str) -> bool:
        async with self._session() as conn:
            alive = await conn.execute(
                sql("SELECT knowledge.heartbeat_ingestion_job(:j, :w)"),
                {"j": job_id, "w": worker},
            )
            return bool(alive.scalar_one())

    async def complete(
        self,
        job_id: uuid.UUID,
        worker: str,
        *,
        chunk_count: int,
        document_id: uuid.UUID | None,
        version_id: uuid.UUID | None,
    ) -> bool:
        async with self._session() as conn:
            if document_id is not None:
                await conn.execute(
                    sql(
                        "UPDATE knowledge.ingestion_job SET document_id = :d "
                        "WHERE id = :j AND status = 'running' AND locked_by = :w"
                    ),
                    {"d": document_id, "j": job_id, "w": worker},
                )
            done = await conn.execute(
                sql("SELECT knowledge.complete_ingestion_job(:j, :w, :v, :n)"),
                {"j": job_id, "w": worker, "v": version_id, "n": chunk_count},
            )
            return bool(done.scalar_one())

    async def fail(
        self, job_id: uuid.UUID, worker: str, *, error_code: str, detail: str | None
    ) -> IngestionStatus | None:
        async with self._session() as conn:
            status = (
                await conn.execute(
                    sql("SELECT knowledge.fail_ingestion_job(:j, :w, :e)"),
                    {"j": job_id, "w": worker, "e": error_code},
                )
            ).scalar_one()
            if status is None:
                return None
            await conn.execute(
                sql(
                    "UPDATE knowledge.ingestion_job SET failure_detail = :d, "
                    "failure_retryable = :r WHERE id = :j"
                ),
                {"d": detail, "r": status == "queued", "j": job_id},
            )
        return cast("IngestionStatus", str(status))

    async def defer(  # noqa: PLR0913 - one job, who holds it, when and for how long
        self,
        job_id: uuid.UUID,
        worker: str,
        *,
        delay: timedelta,
        wait_limit: timedelta,
        error_code: str,
        detail: str,
    ) -> IngestionStatus | None:
        async with self._session() as conn:
            row = (
                await conn.execute(
                    sql(
                        "UPDATE knowledge.ingestion_job SET status = 'queued', "
                        "attempts = greatest(attempts - 1, 0), "
                        "run_after = clock_timestamp() + make_interval(secs => :d), "
                        "error_code = :e, failure_detail = :t, failure_retryable = true, "
                        "locked_by = NULL, locked_at = NULL "
                        "WHERE id = :j AND status = 'running' AND locked_by = :w "
                        "AND created_at > clock_timestamp() - make_interval(secs => :l) "
                        "RETURNING status"
                    ),
                    {
                        "d": delay.total_seconds(),
                        "l": wait_limit.total_seconds(),
                        "e": error_code,
                        "t": detail,
                        "j": job_id,
                        "w": worker,
                    },
                )
            ).first()
        if row is not None:
            return "queued"
        # Too old (or not ours): the ordinary failure path counts it and decides.
        return await self.fail(job_id, worker, error_code=error_code, detail=SCAN_TIMEOUT)

    async def quarantine(
        self, job_id: uuid.UUID, worker: str, *, error_code: str, detail: str | None
    ) -> bool:
        async with self._session() as conn:
            done = await conn.execute(
                sql("SELECT knowledge.quarantine_ingestion_job(:j, :w, :e, :d)"),
                {"j": job_id, "w": worker, "e": error_code, "d": detail},
            )
            return bool(done.scalar_one())

    async def quarantined(self, limit: int) -> list[IngestionJobRow]:
        async with self._session() as conn:
            rows = await conn.execute(
                sql(
                    "SELECT * FROM knowledge.ingestion_job "
                    "WHERE status IN ('quarantined', 'failed') "
                    "ORDER BY finished_at DESC NULLS LAST, id DESC LIMIT :n"
                ),
                {"n": max(1, min(limit, 500))},
            )
            return [job_row(r) for r in rows.mappings()]

    async def reap(self, stale_after: timedelta) -> int:
        async with self._session() as conn:
            count = await conn.execute(
                sql("SELECT knowledge.reap_stale_ingestion_jobs(:i)"), {"i": stale_after}
            )
            return int(count.scalar_one())


class PostgresKnowledgeIntake:
    """`KnowledgeIntake` for the worker: collections, family documents, content checks."""

    def __init__(self, engine: AsyncEngine, org_id: uuid.UUID, roles: Sequence[str] = ()) -> None:
        self._engine = engine
        self._org = org_id
        self._roles = tuple(roles)

    async def collection(self, ref: str) -> CollectionRef | None:
        try:
            by_id: uuid.UUID | None = uuid.UUID(ref)
        except ValueError:
            by_id = None
        async with scoped(self._engine, self._org, self._roles) as conn:
            row = (
                await conn.execute(
                    sql(
                        "SELECT id, name, privacy_class, default_audience, personal_data "
                        "FROM knowledge.collection WHERE org_id = :o AND status = 'active' "
                        "AND (id = :i OR (CAST(:i AS uuid) IS NULL AND name = :n))"
                    ),
                    {"o": self._org, "i": by_id, "n": ref},
                )
            ).first()
        if row is None:
            return None
        privacy = str(row.privacy_class)
        if privacy not in _PRIVACY:
            raise ValueError(f"unknown privacy class {privacy!r}")
        return CollectionRef(
            id=cast("uuid.UUID", row.id),
            name=str(row.name),
            privacy_class=cast("PrivacyClass", privacy),
            audience=frozenset(cast("list[str]", row.default_audience)),
            hold_personal_data=row.personal_data == "hold",
        )

    async def family_document(
        self, collection_id: uuid.UUID, family: str, title: str | None
    ) -> uuid.UUID:
        if not family or len(family) > 200:  # the job column's limit
            raise ValueError("family must be 1 to 200 characters")
        async with scoped(self._engine, self._org) as conn:
            # One document per (collection, family). The advisory lock serialises two workers
            # creating the same family; there is no unique index on external_ref to lean on.
            await conn.execute(
                sql("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"{collection_id}:{family}"},
            )
            found = (
                await conn.execute(
                    sql(
                        "SELECT id FROM knowledge.document WHERE org_id = :o "
                        "AND collection_id = :c AND external_ref = :f"
                    ),
                    {"o": self._org, "c": collection_id, "f": family},
                )
            ).first()
            if found is not None:
                await conn.execute(
                    sql("UPDATE knowledge.document SET title = coalesce(:t, title) WHERE id = :d"),
                    {"t": title, "d": found.id},
                )
                return cast("uuid.UUID", found.id)
            created = uuid.uuid4()
            await conn.execute(
                sql(
                    "INSERT INTO knowledge.document (id, org_id, collection_id, title, "
                    "external_ref) VALUES (:d, :o, :c, :t, :f)"
                ),
                {
                    "d": created,
                    "o": self._org,
                    "c": collection_id,
                    "t": title or family,
                    "f": family,
                },
            )
            return created

    async def version_with_content(
        self, collection_id: uuid.UUID, family: str, sha256: str | None
    ) -> uuid.UUID | None:
        async with scoped(self._engine, self._org) as conn:
            hit = await conn.execute(
                sql(
                    "SELECT v.id FROM knowledge.document d "
                    "JOIN knowledge.document_version v ON v.document_id = d.id "
                    "WHERE d.org_id = :o AND d.collection_id = :c AND d.external_ref = :f "
                    "AND (CAST(:s AS text) IS NULL OR v.sha256 = :s) AND v.status = 'effective' "
                    "AND (upper_inf(v.valid) OR upper(v.valid) > now()) "
                    "ORDER BY lower(v.valid) LIMIT 1"
                ),
                {"o": self._org, "c": collection_id, "f": family, "s": sha256},
            )
            return cast("uuid.UUID | None", hit.scalar_one_or_none())

    async def stored_chunks(self, version_id: uuid.UUID) -> list[NewChunk]:
        async with scoped(self._engine, self._org) as conn:
            rows = await conn.execute(
                sql(
                    "SELECT content, audience, page_start, page_end, breadcrumb, bboxes "
                    "FROM knowledge.chunk WHERE org_id = :o AND document_version_id = :v "
                    "AND status = 'effective' ORDER BY ordinal"
                ),
                {"o": self._org, "v": version_id},
            )
            return [
                NewChunk(
                    content=row.content,
                    embedding=(),
                    audience=frozenset(row.audience),
                    page_start=row.page_start,
                    page_end=row.page_end,
                    breadcrumb=tuple(row.breadcrumb),
                    bboxes=tuple((page, x0, y0, x1, y1) for page, x0, y0, x1, y1 in row.bboxes),
                )
                for row in rows
            ]

    async def object_exists(self, object_id: uuid.UUID) -> bool:
        async with scoped(self._engine, self._org) as conn:
            hit = await conn.execute(
                sql(
                    "SELECT EXISTS (SELECT 1 FROM storage.stored_object WHERE id = :i "
                    "AND org_id = :o AND deleted_at IS NULL AND scan_status <> 'blocked')"
                ),
                {"i": object_id, "o": self._org},
            )
            return bool(hit.scalar_one())

    async def file_name(self, object_id: uuid.UUID) -> str | None:
        async with scoped(self._engine, self._org) as conn:
            hit = await conn.execute(
                sql("SELECT display_name FROM storage.stored_object WHERE id = :i AND org_id = :o"),
                {"i": object_id, "o": self._org},
            )
            name = hit.scalar_one_or_none()
            return str(name) if name else None
