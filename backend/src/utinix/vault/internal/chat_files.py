"""`ChatFileStore` on Postgres (migration 0027): the Lens file flow's chunks.

The API side runs as the caller (request context set, row-level security on). The worker side
calls only the SECURITY DEFINER functions, which check the claim.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import cast
from uuid import UUID

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault.ports import (
    CHAT_FILE_SEARCH_MAX,
    AttachmentKind,
    ChatFileChunk,
    ChatFileHit,
    ChatFileOutline,
    ClaimedChatFile,
    Requester,
    UploadedFile,
    check_chat_file_chunks,
)


def _vector(values: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


class PostgresChatFileStore:
    """Adapter the real server and worker use; must match `FakeChatFileStore`."""

    def __init__(self, engine: AsyncEngine, org_id: UUID | None = None) -> None:
        self._engine = engine
        self._org_id = org_id  # the worker's organisation; the API passes the caller's

    @asynccontextmanager
    async def _as(self, who: Requester) -> AsyncGenerator[AsyncConnection]:
        async with self._engine.begin() as conn:
            await conn.execute(
                sql("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
                {"o": who.org_id, "u": who.user_id},
            )
            yield conn

    async def uploaded_file(self, who: Requester, object_id: UUID) -> UploadedFile | None:
        async with self._as(who) as conn:
            row = (
                await conn.execute(
                    sql(
                        "SELECT id, sha256, size_bytes, sniffed_mime, display_name, scan_status "
                        "FROM storage.stored_object WHERE id = :id AND created_by = :u "
                        "AND deleted_at IS NULL"
                    ),
                    {"id": object_id, "u": who.user_id},
                )
            ).one_or_none()
        if row is None:
            return None
        return UploadedFile(
            object_id=row.id,
            sha256=row.sha256,
            size_bytes=row.size_bytes,
            mime=row.sniffed_mime,
            display_name=MaskedText(row.display_name or "file"),
            blocked=row.scan_status == "blocked",
        )

    async def search(
        self, who: Requester, chat_id: UUID, query: str, dense: Sequence[float], k: int = 10
    ) -> list[ChatFileHit]:
        if not 1 <= k <= CHAT_FILE_SEARCH_MAX:
            return []
        async with self._as(who) as conn:
            rows = (
                await conn.execute(
                    sql(
                        "SELECT chunk_id, attachment_id, filename, content, page, breadcrumb, "
                        "score FROM conversation.search_attachment_chunks("
                        "CAST(:chat AS uuid), :q, CAST(:d AS vector), :k)"
                    ),
                    {"chat": chat_id, "q": query, "d": _vector(dense), "k": k},
                )
            ).all()
        return [
            ChatFileHit(
                chunk_id=r.chunk_id,
                attachment_id=r.attachment_id,
                filename=MaskedText(r.filename),
                content=r.content,
                page=r.page,
                breadcrumb=tuple(r.breadcrumb),
                score=float(r.score),
            )
            for r in rows
        ]

    async def outline(self, who: Requester, chat_id: UUID, limit: int) -> ChatFileOutline:
        if not 1 <= limit <= CHAT_FILE_SEARCH_MAX:
            return ChatFileOutline(ready=False, chunks=())  # fail closed, as search does
        async with self._as(who) as conn:  # as the caller: row-level security filters (I-5)
            rows = (
                await conn.execute(
                    sql(
                        "SELECT k.id AS chunk_id, k.attachment_id, a.filename, k.content, "
                        "k.page, k.breadcrumb FROM conversation.attachment_chunk k "
                        "JOIN conversation.attachment a ON a.id = k.attachment_id "
                        "JOIN conversation.chat c ON c.id = k.chat_id "
                        "WHERE k.chat_id = :chat AND a.status = 'ready' "
                        "AND a.deleted_at IS NULL AND c.deleted_at IS NULL "
                        "ORDER BY a.created_at, a.id, k.ordinal LIMIT :n"
                    ),
                    {"chat": chat_id, "n": limit + 1},  # one more tells "too many" apart
                )
            ).all()
        if len(rows) > limit:
            return ChatFileOutline(ready=True, chunks=())
        hits = tuple(
            ChatFileHit(
                chunk_id=r.chunk_id,
                attachment_id=r.attachment_id,
                filename=MaskedText(r.filename),
                content=r.content,
                page=r.page,
                breadcrumb=tuple(r.breadcrumb),
                score=0.0,
            )
            for r in rows
        )
        return ChatFileOutline(ready=bool(hits), chunks=hits)

    async def claim_next(self, worker: str) -> ClaimedChatFile | None:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    sql(
                        "SELECT attachment_id, object_id, kind, mime, created_at "
                        "FROM conversation.claim_next_attachment(:o, :w)"
                    ),
                    {"o": self._org_id, "w": worker},
                )
            ).one_or_none()
        if row is None:
            return None
        return ClaimedChatFile(
            attachment_id=row.attachment_id,
            object_id=row.object_id,
            kind=cast("AttachmentKind", row.kind),  # the CHECK constraint keeps it in the set
            mime=row.mime,
            created_at=row.created_at,
        )

    async def store_chunks(
        self, worker: str, attachment_id: UUID, chunks: Sequence[ChatFileChunk]
    ) -> bool:
        check_chat_file_chunks(chunks)
        payload = json.dumps(
            [
                {
                    "ordinal": c.ordinal,
                    "content": c.content,
                    "breadcrumb": list(c.breadcrumb),
                    "page": c.page,
                    "embedding": _vector(c.embedding),
                }
                for c in chunks
            ]
        )
        async with self._engine.begin() as conn:
            result = await conn.execute(
                sql("SELECT conversation.store_attachment_chunks(:id, :w, CAST(:c AS jsonb))"),
                {"id": attachment_id, "w": worker, "c": payload},
            )
            return bool(result.scalar_one())

    async def release(self, worker: str, attachment_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                sql("SELECT conversation.release_attachment(:id, :w)"),
                {"id": attachment_id, "w": worker},
            )
            return bool(result.scalar_one())

    async def reap(self, older_than: timedelta) -> int:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                sql("SELECT conversation.reap_attachments(:o, :after)"),
                {"o": self._org_id, "after": older_than},
            )
            return int(result.scalar_one())
