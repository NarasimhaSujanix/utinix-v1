"""Postgres adapter for `ChunkRepository`: atomic version publishing (ADR 0006 point 6).

Runs as `utinix_worker`; RLS limits it to `app.org_id`, which it sets per transaction.

Owner: Vault (Indra).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    SHA256,
    ClaimLostError,
    JobCompletion,
    NewChunk,
    validate_new_chunks,
    validate_window,
)

_CLOSE = (
    "UPDATE knowledge.{table} SET valid = tstzrange(lower(valid), :t) "
    "WHERE {key} = :id AND status = 'effective' AND (upper_inf(valid) OR upper(valid) > :t)"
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
        validate_new_chunks(chunks, effective_from)
        validate_window(effective_from, effective_to)
        if sha256 is not None and not SHA256.fullmatch(sha256):
            raise ValueError("sha256 must be a hex digest")
        version_id = uuid.uuid4()
        async with _begin(self._engine) as conn:
            await conn.execute(
                text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)}
            )
            # Lock the document so two publishers cannot interleave.
            locked = await conn.execute(
                text("SELECT id FROM knowledge.document WHERE id = :d FOR UPDATE"),
                {"d": document_id},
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
            if current is not None:
                if effective_from <= current.starts:
                    raise ValueError("effective_from must be after the current version starts")
                t = {"t": effective_from}
                for table, key, ident in (
                    ("document_version", "id", current.id),
                    ("chunk", "document_version_id", current.id),
                    ("clause", "document_id", document_id),
                ):
                    await conn.execute(
                        text(_CLOSE.format(table=table, key=key)), {**t, "id": ident}
                    )
            await conn.execute(
                text(
                    "INSERT INTO knowledge.document_version (id, org_id, document_id, "
                    "version_no, status, valid, sha256) SELECT :v, :o, :d, "
                    "coalesce(max(version_no), 0) + 1, 'effective', tstzrange(:t, :until), :sha "
                    "FROM knowledge.document_version WHERE document_id = :d"
                ),
                {
                    "v": version_id,
                    "o": org_id,
                    "d": document_id,
                    "t": effective_from,
                    "until": effective_to,
                    "sha": sha256,
                },
            )
            clauses: dict[str, uuid.UUID] = {}
            for key in dict.fromkeys(c.clause_key for c in chunks if c.clause_key):
                clauses[key] = uuid.uuid4()
                await conn.execute(
                    text(
                        "INSERT INTO knowledge.clause (id, org_id, document_id, "
                        "document_version_id, clause_key, status, valid) VALUES "
                        "(:id, :o, :d, :v, :k, 'effective', tstzrange(:t, :u))"
                    ),
                    {"id": clauses[key], "o": org_id, "d": document_id, "v": version_id,
                     "k": key, "t": effective_from, "u": effective_to},
                )  # fmt: skip
            for ordinal, chunk in enumerate(chunks):
                await conn.execute(
                    text(
                        "INSERT INTO knowledge.chunk (id, org_id, document_version_id, "
                        "clause_id, ordinal, audience, status, valid, content, embedding, "
                        "page_start, page_end, breadcrumb, bboxes) "
                        "VALUES (:id, :o, :v, :c, :n, :a, 'effective', tstzrange(:t, :u), "
                        ":content, CAST(:e AS vector), :ps, :pe, :bc, CAST(:bb AS jsonb))"
                    ),
                    {"id": uuid.uuid4(), "o": org_id, "v": version_id,
                     "c": clauses.get(chunk.clause_key or ""), "n": ordinal,
                     "a": sorted(chunk.audience), "t": effective_from, "u": effective_to,
                     "content": chunk.content,
                     "e": "[" + ",".join(repr(float(x)) for x in chunk.embedding) + "]",
                     "ps": chunk.page_start, "pe": chunk.page_end, "bc": list(chunk.breadcrumb),
                     "bb": json.dumps([[int(b[0]), *b[1:]] for b in chunk.bboxes])},
                )  # fmt: skip
            if complete is not None:
                await _complete(conn, complete, document_id, version_id)
        return version_id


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
