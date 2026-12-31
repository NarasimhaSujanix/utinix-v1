"""Postgres adapter for `ChunkRepository`: atomic version publishing (ADR 0006 point 6).

Also `HeldVersions` (ADR 0032): the same write as a draft, which retrieval never returns.

Runs as `utinix_worker`; RLS limits it to `app.org_id`, which it sets per transaction.

Owner: Vault (Indra).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    SHA256,
    ClaimLostError,
    JobCompletion,
    JobHold,
    NewChunk,
    VersionChangedError,
    check_job_hold,
    held_findings_json,
    validate_new_chunks,
    validate_window,
)

_CLOSE = (
    "UPDATE knowledge.{table} SET valid = tstzrange(lower(valid), :t) "
    "WHERE {key} = :id AND status = 'effective' AND (upper_inf(valid) OR upper(valid) > :t)"
)
_RETITLE = (
    "UPDATE knowledge.document d SET title = :t FROM knowledge.document_version v "
    "WHERE v.id = :v AND d.id = v.document_id AND NOT EXISTS (SELECT 1 FROM "
    "knowledge.document_version o WHERE o.document_id = d.id AND o.status = 'effective' "
    "AND lower(o.valid) > lower(v.valid))"
)
_SUPERSEDE = (
    "UPDATE knowledge.{table} SET status = 'superseded' "
    "WHERE document_version_id = :v AND status = 'effective'"
)


@asynccontextmanager
async def _begin(engine: AsyncEngine) -> AsyncGenerator[AsyncConnection]:
    """A transaction; a database outage leaves as a retryable `ConnectionError` (#86)."""
    with outages_as_connection_error():
        async with engine.begin() as conn:
            yield conn


class PostgresChunkRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def publish_version(  # noqa: PLR0913 - keyword-only options after the version
        self,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
        *,
        sha256: str | None = None,
        effective_to: datetime | None = None,
        complete: JobCompletion | None = None,
    ) -> uuid.UUID:
        _validate(chunks, effective_from, effective_to, sha256)
        version = _Version(uuid.uuid4(), org_id, document_id, effective_from, effective_to)
        async with _begin(self._engine) as conn:
            await conn.execute(
                text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)}
            )
            current = await _lock_and_find_current(conn, document_id, effective_from)
            if current is not None:
                t = {"t": effective_from}
                for table, key, ident in (
                    ("document_version", "id", current),
                    ("chunk", "document_version_id", current),
                    ("clause", "document_id", document_id),
                ):
                    await conn.execute(
                        text(_CLOSE.format(table=table, key=key)), {**t, "id": ident}
                    )
            await _write(conn, version, chunks, sha256, "effective")
            if complete is not None:
                await _complete(conn, complete, document_id, version.id)
        return version.id

    async def replace_chunks(  # noqa: PLR0913 - keyword-only options after the chunks
        self,
        org_id: uuid.UUID,
        version_id: uuid.UUID,
        chunks: Sequence[NewChunk],
        *,
        sha256: str,
        complete: JobCompletion,
        reread: bool = False,
        title: str | None = None,
    ) -> None:
        async with _begin(self._engine) as conn:
            await conn.execute(
                text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)}
            )
            version = await _lock_version(conn, org_id, version_id, None if reread else sha256)
            _validate(chunks, version.start, version.end, sha256)
            for table in ("chunk", "clause"):  # first: one effective clause per key and period
                await conn.execute(text(_SUPERSEDE.format(table=table)), {"v": version_id})
            if reread:
                await conn.execute(
                    text("UPDATE knowledge.document_version SET sha256 = :s WHERE id = :v"),
                    {"s": sha256, "v": version_id},
                )
            if title is not None:
                await conn.execute(text(_RETITLE), {"t": title, "v": version_id})
            following = await conn.execute(
                text(
                    "SELECT coalesce(max(ordinal), -1) + 1 FROM knowledge.chunk "
                    "WHERE document_version_id = :v"
                ),
                {"v": version_id},
            )
            await _write_chunks(conn, version, chunks, "effective", following.scalar_one())
            await _complete(conn, complete, version.document_id, version_id)

    async def hold_version(  # noqa: PLR0913 - mirrors publish_version
        self,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
        *,
        hold: JobHold,
        sha256: str | None = None,
        effective_to: datetime | None = None,
    ) -> uuid.UUID:
        _validate(chunks, effective_from, effective_to, sha256)
        check_job_hold(hold)
        # NULL findings hold the job for personal data (migration 0034).
        findings = None if hold.personal_data else held_findings_json(hold.findings)
        version = _Version(uuid.uuid4(), org_id, document_id, effective_from, effective_to)
        async with _begin(self._engine) as conn:
            await conn.execute(
                text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)}
            )
            # The claim first: nothing is written for a job that is no longer ours, and the
            # row lock keeps the reaper from handing it on before this transaction ends.
            claimed = await conn.execute(
                text(
                    "SELECT 1 FROM knowledge.ingestion_job WHERE id = :j AND status = 'running' "
                    "AND locked_by = :w FOR UPDATE"
                ),
                {"j": hold.job_id, "w": hold.worker},
            )
            if claimed.first() is None:
                raise ClaimLostError("the job is no longer held by this worker")
            # The version in force is only looked at: a draft closes nothing. The same rule as
            # a publish applies now, so a draft that could never be accepted is not kept.
            await _lock_and_find_current(conn, document_id, effective_from)
            await _write(conn, version, chunks, sha256, "draft")
            held = await conn.execute(
                text(
                    "SELECT knowledge.hold_ingestion_job(:j, :w, :v, :n, CAST(:f AS jsonb))"
                ),
                {"j": hold.job_id, "w": hold.worker, "v": version.id, "n": hold.chunk_count,
                 "f": findings},
            )  # fmt: skip
            if not held.scalar_one():
                raise ClaimLostError("the job is no longer held by this worker")
        return version.id


@dataclass(frozen=True, slots=True)
class _Version:
    """The version being written: its id, whose it is and when it is in force."""

    id: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    start: datetime
    end: datetime | None


def _validate(
    chunks: Sequence[NewChunk],
    effective_from: datetime,
    effective_to: datetime | None,
    sha256: str | None,
) -> None:
    validate_new_chunks(chunks, effective_from)
    validate_window(effective_from, effective_to)
    if sha256 is not None and not SHA256.fullmatch(sha256):
        raise ValueError("sha256 must be a hex digest")


async def _lock_and_find_current(
    conn: AsyncConnection, document_id: uuid.UUID, effective_from: datetime
) -> uuid.UUID | None:
    """Lock the document so two writers cannot interleave; the version in force, if any."""
    locked = await conn.execute(
        text("SELECT id FROM knowledge.document WHERE id = :d FOR UPDATE"), {"d": document_id}
    )
    if locked.first() is None:
        raise LookupError("document not found for this org")
    current = (
        await conn.execute(
            text(
                "SELECT id, lower(valid) AS starts FROM knowledge.document_version "
                "WHERE document_id = :d AND status = 'effective' "
                "ORDER BY lower(valid) DESC LIMIT 1"
            ),
            {"d": document_id},
        )
    ).first()
    if current is None:
        return None
    if effective_from <= current.starts:
        raise ValueError("effective_from must be after the current version starts")
    return cast("uuid.UUID", current.id)


async def _lock_version(
    conn: AsyncConnection, org_id: uuid.UUID, version_id: uuid.UUID, sha256: str | None
) -> _Version:
    """Lock the version's document as a publish does; the version, if it is still in force and
    still holds this text (any text when `sha256` is None)."""
    await conn.execute(
        text(
            "SELECT 1 FROM knowledge.document WHERE id = (SELECT document_id "
            "FROM knowledge.document_version WHERE id = :v) FOR UPDATE"
        ),
        {"v": version_id},
    )
    # Read after the lock, so a publish that held it is seen. Another organisation's version is
    # no row at all (RLS).
    found = (
        await conn.execute(
            text(
                "SELECT document_id, lower(valid) AS starts, upper(valid) AS ends "
                "FROM knowledge.document_version WHERE id = :v AND status = 'effective' "
                "AND (CAST(:s AS text) IS NULL OR sha256 = :s) "
                "AND (upper_inf(valid) OR upper(valid) > clock_timestamp())"
            ),
            {"v": version_id, "s": sha256},
        )
    ).first()
    if found is None:
        raise VersionChangedError("the version has ended or holds another text")
    return _Version(version_id, org_id, found.document_id, found.starts, found.ends)


async def _write(
    conn: AsyncConnection,
    version: _Version,
    chunks: Sequence[NewChunk],
    sha256: str | None,
    status: Literal["effective", "draft"],
) -> None:
    """Insert the version, its clauses and its chunks, all with one status and one period."""
    await conn.execute(
        text(
            "INSERT INTO knowledge.document_version (id, org_id, document_id, "
            "version_no, status, valid, sha256) SELECT :v, :o, :d, "
            "coalesce(max(version_no), 0) + 1, :st, tstzrange(:t, :u), :sha "
            "FROM knowledge.document_version WHERE document_id = :d"
        ),
        {**_scope(version, status), "d": version.document_id, "sha": sha256},
    )
    await _write_chunks(conn, version, chunks, status, 0)


def _scope(version: _Version, status: str) -> dict[str, object]:
    return {"o": version.org_id, "v": version.id, "st": status, "t": version.start,
            "u": version.end}  # fmt: skip


async def _write_chunks(
    conn: AsyncConnection,
    version: _Version,
    chunks: Sequence[NewChunk],
    status: Literal["effective", "draft"],
    first_ordinal: int,
) -> None:
    """Insert the version's clauses and chunks, numbered from `first_ordinal`."""
    scope = _scope(version, status)
    clauses: dict[str, uuid.UUID] = {}
    for key in dict.fromkeys(c.clause_key for c in chunks if c.clause_key):
        clauses[key] = uuid.uuid4()
        await conn.execute(
            text(
                "INSERT INTO knowledge.clause (id, org_id, document_id, "
                "document_version_id, clause_key, status, valid) VALUES "
                "(:id, :o, :d, :v, :k, :st, tstzrange(:t, :u))"
            ),
            {**scope, "id": clauses[key], "d": version.document_id, "k": key},
        )
    for ordinal, chunk in enumerate(chunks, first_ordinal):
        await conn.execute(
            text(
                "INSERT INTO knowledge.chunk (id, org_id, document_version_id, "
                "clause_id, ordinal, audience, status, valid, content, embedding, "
                "page_start, page_end, breadcrumb, bboxes) "
                "VALUES (:id, :o, :v, :c, :n, :a, :st, tstzrange(:t, :u), "
                ":content, CAST(:e AS vector), :ps, :pe, :bc, CAST(:bb AS jsonb))"
            ),
            {**scope, "id": uuid.uuid4(),
             "c": clauses.get(chunk.clause_key or ""), "n": ordinal,
             "a": sorted(chunk.audience), "content": chunk.content,
             "e": "[" + ",".join(repr(float(x)) for x in chunk.embedding) + "]",
             "ps": chunk.page_start, "pe": chunk.page_end, "bc": list(chunk.breadcrumb),
             "bb": json.dumps([[int(b[0]), *b[1:]] for b in chunk.bboxes])},
        )  # fmt: skip


async def _complete(
    conn: AsyncConnection, complete: JobCompletion, document_id: uuid.UUID, version_id: uuid.UUID
) -> None:
    """Finish the job inside the publishing transaction; a lost claim rolls the publish back."""
    await conn.execute(
        text(
            "UPDATE knowledge.ingestion_job SET document_id = :d "
            "WHERE id = :j AND status = 'running' AND locked_by = :w"
        ),
        {"d": document_id, "j": complete.job_id, "w": complete.worker},
    )
    done = await conn.execute(
        text("SELECT knowledge.complete_ingestion_job(:j, :w, :v, :n)"),
        {"j": complete.job_id, "w": complete.worker, "v": version_id, "n": complete.chunk_count},
    )
    if not done.scalar_one():
        raise ClaimLostError("the job is no longer held by this worker")
