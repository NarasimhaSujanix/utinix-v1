"""Postgres adapter for `AttachmentRepository` (conversation.attachment, migration 0019).

The API side runs as ``utinix_api`` with the caller's org and user in the request context, so
RLS limits every read and write to the caller's own rows (I-5). The worker side runs as
``utinix_worker`` and only sees the table through three SECURITY DEFINER functions
(``claim_attachment``, ``finish_attachment``, ``quarantine_attachment``) that keep the state
machine and check the claim.

Owner: Vault (Indra).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import Row
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault.ports import (
    AttachmentKind,
    AttachmentStatus,
    NewAttachment,
    Requester,
    StoredAttachment,
    check_new_attachment,
)

_SELECT = (
    "id, chat_id, filename, kind, mime, size_bytes, sha256, object_id, status, chunk_count, "
    "error_code, created_at, updated_at"
)


@asynccontextmanager
async def _as_user(engine: AsyncEngine, who: Requester) -> AsyncGenerator[AsyncConnection]:
    async with engine.begin() as conn:
        await conn.execute(
            sql("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
            {"o": who.org_id, "u": who.user_id},
        )
        yield conn


def _row_to_stored(row: Row[tuple[UUID, UUID, str, str, str, int, str, UUID,
                                   str, int | None, str | None,
                                   datetime, datetime]]) -> StoredAttachment:  # fmt: skip
    return StoredAttachment(
        id=row.id,
        chat_id=row.chat_id,
        filename=MaskedText(row.filename),
        kind=cast("AttachmentKind", row.kind),  # the CHECK constraint keeps the column in sync
        mime=row.mime,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        object_id=row.object_id,
        status=cast("AttachmentStatus", row.status),
        chunk_count=row.chunk_count,
        error_code=row.error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class PostgresAttachmentRepository:
    """Adapter the real server uses; must match `FakeAttachmentRepository` to the letter."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create(self, who: Requester, new: NewAttachment) -> StoredAttachment:
        check_new_attachment(new)
        async with _as_user(self._engine, who) as conn:
            # Idempotency: a live row with this (chat_id, sha256) wins the race through the
            # unique partial index; otherwise insert. We check first so a repeat upload does
            # not even try to insert and raise.
            existing = await conn.execute(
                sql(
                    f"SELECT {_SELECT} FROM conversation.attachment "  # noqa: S608
                    f"WHERE chat_id = :c AND sha256 = :s AND deleted_at IS NULL"
                ),
                {"c": new.chat_id, "s": new.sha256},
            )
            found = existing.first()
            if found is not None:
                return _row_to_stored(found)
            chat_exists = await conn.execute(
                # Locked, so a chat being removed cannot miss this file (0027's trigger).
                sql(
                    "SELECT 1 FROM conversation.chat WHERE id = :c AND deleted_at IS NULL FOR SHARE"
                ),
                {"c": new.chat_id},
            )
            if chat_exists.first() is None:
                raise LookupError("chat not found for this user")
            insert_sql = (
                "INSERT INTO conversation.attachment "  # noqa: S608 - _SELECT is a constant
                "(org_id, user_id, chat_id, filename, kind, mime, size_bytes, sha256, "
                "object_id) VALUES (:o, :u, :c, :f, :k, :m, :sz, :sha, :obj) "
                f"RETURNING {_SELECT}"
            )
            inserted = await conn.execute(
                sql(insert_sql),
                {
                    "o": who.org_id,
                    "u": who.user_id,
                    "c": new.chat_id,
                    "f": new.filename.value,
                    "k": new.kind,
                    "m": new.mime,
                    "sz": new.size_bytes,
                    "sha": new.sha256,
                    "obj": new.object_id,
                },
            )
            return _row_to_stored(inserted.one())

    async def get(
        self, who: Requester, chat_id: UUID, attachment_id: UUID
    ) -> StoredAttachment | None:
        async with _as_user(self._engine, who) as conn:
            result = await conn.execute(
                sql(
                    f"SELECT {_SELECT} FROM conversation.attachment "  # noqa: S608
                    f"WHERE id = :id AND chat_id = :c AND deleted_at IS NULL"
                ),
                {"id": attachment_id, "c": chat_id},
            )
            row = result.first()
            return None if row is None else _row_to_stored(row)

    async def list_for_chat(self, who: Requester, chat_id: UUID) -> list[StoredAttachment]:
        async with _as_user(self._engine, who) as conn:
            result = await conn.execute(
                sql(
                    f"SELECT {_SELECT} FROM conversation.attachment "  # noqa: S608
                    f"WHERE chat_id = :c AND deleted_at IS NULL ORDER BY created_at, id"
                ),
                {"c": chat_id},
            )
            return [_row_to_stored(r) for r in result.all()]

    async def chat_total_bytes(self, who: Requester, chat_id: UUID) -> int:
        async with _as_user(self._engine, who) as conn:
            result = await conn.execute(
                sql(
                    "SELECT COALESCE(SUM(size_bytes), 0)::bigint "
                    "FROM conversation.attachment WHERE chat_id = :c AND deleted_at IS NULL"
                ),
                {"c": chat_id},
            )
            return int(result.scalar_one())

    async def delete(self, who: Requester, chat_id: UUID, attachment_id: UUID) -> bool:
        async with _as_user(self._engine, who) as conn:
            result = await conn.execute(
                sql(
                    "UPDATE conversation.attachment SET deleted_at = now() "
                    "WHERE id = :id AND chat_id = :c AND deleted_at IS NULL"
                ),
                {"id": attachment_id, "c": chat_id},
            )
            return result.rowcount > 0

    # Worker side: the three SECURITY DEFINER functions. The worker engine has no RLS context
    # for a user; each function checks its own preconditions.

    async def mark_ingesting(self, worker: str, attachment_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                sql("SELECT conversation.claim_attachment(:id, :w)"),
                {"id": attachment_id, "w": worker},
            )
            return bool(result.scalar_one())

    async def mark_ready(self, worker: str, attachment_id: UUID, *, chunk_count: int) -> bool:
        if chunk_count < 0:
            raise ValueError("chunk_count must be >= 0")
        async with self._engine.begin() as conn:
            result = await conn.execute(
                sql("SELECT conversation.finish_attachment(:id, :w, 'ready', :cc, NULL)"),
                {"id": attachment_id, "w": worker, "cc": chunk_count},
            )
            return bool(result.scalar_one())

    async def mark_failed(
        self, worker: str, attachment_id: UUID, *, error_code: str, detail: str | None = None
    ) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                sql("SELECT conversation.finish_attachment(:id, :w, 'failed', NULL, :e)"),
                {"id": attachment_id, "w": worker, "e": error_code},
            )
            return bool(result.scalar_one())

    async def mark_quarantined(
        self, worker: str, attachment_id: UUID, *, error_code: str, detail: str | None = None
    ) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                sql("SELECT conversation.quarantine_attachment(:id, :w, :e)"),
                {"id": attachment_id, "w": worker, "e": error_code},
            )
            return bool(result.scalar_one())
