"""Postgres adapter for `RetrievalPort`: a thin caller of `retrieval.search_chunks()` (ADR 0006).

All filtering happens inside the SQL function. This adapter only validates input, bounds the time
the call may take, and turns any storage failure into `[]` (fail closed).

Owner: Vault (Indra).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.ports import RetrievalScope, RetrievedChunk, require_aware

EMBEDDING_DIM = 1024
STATEMENT_TIMEOUT_MS = 2000
MAX_K = 100

_log = logging.getLogger(__name__)
_SEARCH = text(
    "SELECT chunk_id, document_version_id, clause_id, content, score, "
    "page_start, page_end, breadcrumb, document_id, title "
    "FROM retrieval.search_chunks(:org, :groups, :query, CAST(:dense AS vector), :as_of, :k)"
)


def _vector_literal(dense: Sequence[float]) -> str:
    if len(dense) != EMBEDDING_DIM:
        raise ValueError(f"dense must have {EMBEDDING_DIM} dimensions, got {len(dense)}")
    return "[" + ",".join(repr(float(x)) for x in dense) + "]"


class PostgresRetrieval:
    """Implements `RetrievalPort` against the `utinix` database as the `utinix_api` role."""

    def __init__(self, engine: AsyncEngine, timeout_ms: int = STATEMENT_TIMEOUT_MS) -> None:
        self._engine = engine
        self._timeout_ms = timeout_ms

    async def retrieve(
        self,
        scope: RetrievalScope,
        text: str,
        dense: Sequence[float],
        as_of: datetime,
        k: int = 20,
    ) -> list[RetrievedChunk]:
        # Caller bugs raise before any query; everything after this fails closed.
        require_aware(as_of)
        vector = _vector_literal(dense)
        if not scope.groups or not 1 <= k <= MAX_K:
            return []
        params = {
            "org": scope.org_id,
            "groups": sorted(scope.groups),
            "query": text,
            "dense": vector,
            "as_of": as_of,
            "k": k,
        }
        try:
            async with self._engine.connect() as conn, conn.begin():
                await conn.exec_driver_sql(f"SET LOCAL statement_timeout = {int(self._timeout_ms)}")
                rows = (await conn.execute(_SEARCH, params)).all()
        except (SQLAlchemyError, OSError, TimeoutError) as error:
            # Error class only: never the query text, groups or ids (I-1).
            _log.warning("vault.retrieval.failed", extra={"error_class": type(error).__name__})
            return []
        return [
            RetrievedChunk(
                chunk_id=row.chunk_id,
                document_version_id=row.document_version_id,
                clause_id=row.clause_id,
                content=row.content,
                score=float(row.score),
                page_start=row.page_start,
                page_end=row.page_end,
                breadcrumb=tuple(row.breadcrumb),
                document_id=row.document_id,
                title=row.title,
            )
            for row in rows
        ]
