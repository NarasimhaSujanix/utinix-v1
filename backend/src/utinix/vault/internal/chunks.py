"""Postgres adapter for `ChunkRepository`: atomic version publishing (ADR 0006 point 6).

Runs as `utinix_worker`; RLS limits it to `app.org_id`, which it sets per transaction.

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.ports import NewChunk, validate_new_chunks

_CLOSE = (
    "UPDATE knowledge.{table} SET valid = tstzrange(lower(valid), :t) "
    "WHERE {key} = :id AND status = 'effective' AND upper_inf(valid)"
)


class PostgresChunkRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def publish_version(
        self,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
    ) -> uuid.UUID:
        validate_new_chunks(chunks, effective_from)
        version_id = uuid.uuid4()
        async with self._engine.begin() as conn:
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
                        "WHERE document_id = :d AND status = 'effective' AND upper_inf(valid)"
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
                    "version_no, status, valid) SELECT :v, :o, :d, coalesce(max(version_no), 0)"
                    " + 1, 'effective', tstzrange(:t, NULL) FROM knowledge.document_version "
                    "WHERE document_id = :d"
                ),
                {"v": version_id, "o": org_id, "d": document_id, "t": effective_from},
            )
            clauses: dict[str, uuid.UUID] = {}
            for key in dict.fromkeys(c.clause_key for c in chunks if c.clause_key):
                clauses[key] = uuid.uuid4()
                await conn.execute(
                    text(
                        "INSERT INTO knowledge.clause (id, org_id, document_id, "
                        "document_version_id, clause_key, status, valid) VALUES "
                        "(:id, :o, :d, :v, :k, 'effective', tstzrange(:t, NULL))"
                    ),
                    {"id": clauses[key], "o": org_id, "d": document_id, "v": version_id,
                     "k": key, "t": effective_from},
                )  # fmt: skip
            for ordinal, chunk in enumerate(chunks):
                await conn.execute(
                    text(
                        "INSERT INTO knowledge.chunk (id, org_id, document_version_id, "
                        "clause_id, ordinal, audience, status, valid, content, embedding) "
                        "VALUES (:id, :o, :v, :c, :n, :a, 'effective', tstzrange(:t, NULL), "
                        ":content, CAST(:e AS vector))"
                    ),
                    {"id": uuid.uuid4(), "o": org_id, "v": version_id,
                     "c": clauses.get(chunk.clause_key or ""), "n": ordinal,
                     "a": sorted(chunk.audience), "t": effective_from, "content": chunk.content,
                     "e": "[" + ",".join(repr(float(x)) for x in chunk.embedding) + "]"},
                )  # fmt: skip
        return version_id
