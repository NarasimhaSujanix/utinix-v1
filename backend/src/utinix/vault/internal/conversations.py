"""Postgres adapters for `ChatRepository` and `MessageRepository` (conversation schema, 0008).

Run as `utinix_api`. Every transaction first sets the verified org and user, so RLS limits each
statement to the caller's own rows; a chat that is not theirs looks like no chat at all. Only
`MaskedText` reaches a text column (I-6). Errors raise; nothing here logs text (I-1).

Owner: Vault (Indra).
"""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Literal
from uuid import UUID

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault.ports import (
    AssistantReply,
    ChatSummary,
    MessageRef,
    NewCitation,
    Requester,
    StoredMessage,
    require_masked,
)

_REASON_CODE = r"^[a-z][a-z_]{0,39}$"


@asynccontextmanager
async def _as_user(engine: AsyncEngine, who: Requester) -> AsyncGenerator[AsyncConnection]:
    async with engine.begin() as conn:
        await conn.execute(
            sql("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
            {"o": who.org_id, "u": who.user_id},
        )
        yield conn


def _masked(value: str | None) -> MaskedText | None:
    return None if value is None else MaskedText(value)


class PostgresChatRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create(self, who: Requester, title: MaskedText | None = None) -> UUID:
        if title is not None:
            require_masked(title, "chat title")
        async with _as_user(self._engine, who) as conn:
            row = await conn.execute(
                sql("INSERT INTO conversation.chat (org_id, user_id, title) "
                     "VALUES (:o, :u, :t) RETURNING id"),
                {"o": who.org_id, "u": who.user_id, "t": title.value if title else None},
            )  # fmt: skip
            return row.scalar_one()

    async def get(self, who: Requester, chat_id: UUID) -> ChatSummary | None:
        query = sql(
            "SELECT id, title, pinned, updated_at FROM conversation.chat "
            "WHERE id = :c AND deleted_at IS NULL"
        )
        async with _as_user(self._engine, who) as conn:
            r = (await conn.execute(query, {"c": chat_id})).first()
            return (
                None if r is None else ChatSummary(r.id, _masked(r.title), r.pinned, r.updated_at)
            )

    async def recent(self, who: Requester, limit: int = 50) -> list[ChatSummary]:
        async with _as_user(self._engine, who) as conn:
            rows = await conn.execute(
                sql("SELECT id, title, pinned, updated_at FROM conversation.chat "
                     "WHERE deleted_at IS NULL ORDER BY pinned DESC, updated_at DESC LIMIT :n"),
                {"n": max(1, min(limit, 200))},
            )  # fmt: skip
            return [ChatSummary(r.id, _masked(r.title), r.pinned, r.updated_at) for r in rows]

    async def rename(self, who: Requester, chat_id: UUID, title: MaskedText) -> bool:
        require_masked(title, "chat title")
        return await self._update(who, chat_id, "title = :v", title.value)

    async def drop_title(self, who: Requester, chat_id: UUID, title: MaskedText) -> bool:
        require_masked(title, "chat title")
        async with _as_user(self._engine, who) as conn:
            result = await conn.execute(
                sql("UPDATE conversation.chat SET title = NULL "
                     "WHERE id = :c AND title = :t AND deleted_at IS NULL"),
                {"c": chat_id, "t": title.value},
            )  # fmt: skip
            return result.rowcount == 1

    async def pin(self, who: Requester, chat_id: UUID, pinned: bool) -> bool:
        return await self._update(who, chat_id, "pinned = :v", pinned)

    async def delete(self, who: Requester, chat_id: UUID) -> bool:
        return await self._update(who, chat_id, "deleted_at = now()", None)

    async def _update(self, who: Requester, chat_id: UUID, assignment: str, value: object) -> bool:
        async with _as_user(self._engine, who) as conn:
            result = await conn.execute(
                sql(f"UPDATE conversation.chat SET {assignment} "  # noqa: S608 - fixed assignments above
                     "WHERE id = :c AND deleted_at IS NULL"),
                {"c": chat_id, "v": value},
            )  # fmt: skip
            return result.rowcount == 1


class PostgresMessageRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_user_message(
        self, who: Requester, chat_id: UUID, text: MaskedText, request_id: UUID | None = None
    ) -> MessageRef:
        require_masked(text, "message text")
        async with _as_user(self._engine, who) as conn:
            await _own_chat(conn, chat_id)
            ref = await self._insert(
                conn, who=who, chat_id=chat_id, role="user", body=text.value, request_id=request_id
            )
            await _touch(conn, chat_id)
            return ref

    async def add_reply(
        self, who: Requester, chat_id: UUID, reply: AssistantReply, request_id: UUID | None = None
    ) -> MessageRef:
        async with _as_user(self._engine, who) as conn:
            await _own_chat(conn, chat_id)
            ref = await self._insert(
                conn,
                who=who,
                chat_id=chat_id,
                role="assistant",
                body=reply.text.value if reply.text else None,
                request_id=request_id,
                reply=reply,
            )
            for ordinal, c in enumerate(reply.citations):
                await conn.execute(
                    sql("INSERT INTO conversation.citation (org_id, message_id, "
                         "message_created_at, user_id, ordinal, chunk_id, document_version_id, "
                         "clause_id, quote) VALUES (:o, :m, :t, :u, :n, :ch, :v, :cl, :q)"),
                    {"o": who.org_id, "m": ref.id, "t": ref.created_at, "u": who.user_id,
                     "n": ordinal, "ch": c.chunk_id, "v": c.document_version_id,
                     "cl": c.clause_id, "q": c.quote},
                )  # fmt: skip
            await _touch(conn, chat_id)
            return ref

    async def history(self, who: Requester, chat_id: UUID, limit: int = 200) -> list[StoredMessage]:
        async with _as_user(self._engine, who) as conn:
            rows = (
                await conn.execute(
                    sql(
                        "SELECT id, created_at, role, text, status, refusal_reason, "
                        "question_flagged "
                        "FROM conversation.message WHERE chat_id = :c "
                        "ORDER BY created_at, id LIMIT :n"
                    ),
                    {"c": chat_id, "n": max(1, min(limit, 1000))},
                )
            ).all()
            cites = (
                await conn.execute(
                    sql(
                        "SELECT c.message_id, c.chunk_id, c.document_version_id, c.quote, "
                        "c.clause_id FROM conversation.citation c JOIN conversation.message m "
                        "ON m.id = c.message_id AND m.created_at = c.message_created_at "
                        "WHERE m.chat_id = :c ORDER BY c.message_id, c.ordinal"
                    ),
                    {"c": chat_id},
                )
            ).all()
        by_message: dict[UUID, list[NewCitation]] = {}
        for c in cites:
            by_message.setdefault(c.message_id, []).append(
                NewCitation(c.chunk_id, c.document_version_id, c.quote, c.clause_id)
            )
        return [
            StoredMessage(
                MessageRef(r.id, r.created_at),
                r.role,
                _masked(r.text),
                r.status,
                r.refusal_reason,
                tuple(by_message.get(r.id, ())),
                r.question_flagged,
            )
            for r in rows
        ]

    async def find(self, who: Requester, message_id: UUID) -> StoredMessage | None:
        """Resolve a bare message id to its `StoredMessage`, scoped to the caller.

        The id is the row's own id or, for an assistant reply, the answer run's id the SSE stream
        carried (`request_id`): the SPA rates a fresh answer by that id before it reloads.
        RLS on `conversation.message` filters out rows whose chat is not owned by this user, so
        another user's message answers `None` here without leaking whether the id exists.
        """
        async with _as_user(self._engine, who) as conn:
            row = (
                await conn.execute(
                    sql(
                        "SELECT id, created_at, role, text, status, refusal_reason, "
                        "question_flagged "
                        "FROM conversation.message "
                        "WHERE id = :m OR (request_id = :m AND role = 'assistant') "
                        "ORDER BY (id = :m) DESC LIMIT 1"
                    ),
                    {"m": message_id},
                )
            ).first()
            if row is None:
                return None
            cites = (
                await conn.execute(
                    sql(
                        "SELECT chunk_id, document_version_id, quote, clause_id "
                        "FROM conversation.citation "
                        "WHERE message_id = :m AND message_created_at = :t ORDER BY ordinal"
                    ),
                    {"m": row.id, "t": row.created_at},
                )
            ).all()
        return StoredMessage(
            MessageRef(row.id, row.created_at),
            row.role,
            _masked(row.text),
            row.status,
            row.refusal_reason,
            tuple(
                NewCitation(c.chunk_id, c.document_version_id, c.quote, c.clause_id) for c in cites
            ),
            row.question_flagged,
        )

    async def rate(
        self,
        who: Requester,
        message: MessageRef,
        rating: Literal["up", "down"],
        reason: str | None = None,
        comment: MaskedText | None = None,
    ) -> None:
        if comment is not None:
            require_masked(comment, "feedback comment")
        if reason is not None and not re.match(_REASON_CODE, reason):
            raise ValueError("feedback reason must be a code from the fixed list")
        async with _as_user(self._engine, who) as conn:
            found = await conn.execute(
                sql("SELECT 1 FROM conversation.message WHERE id = :m AND created_at = :t"),
                {"m": message.id, "t": message.created_at},
            )
            if found.first() is None:
                raise LookupError("message not found for this user")
            await conn.execute(
                sql("INSERT INTO conversation.feedback (org_id, message_id, message_created_at, "
                     "user_id, rating, reason, comment) VALUES (:o, :m, :t, :u, :r, :why, :c) "
                     "ON CONFLICT (message_id, user_id) DO UPDATE SET rating = EXCLUDED.rating, "
                     "reason = EXCLUDED.reason, comment = EXCLUDED.comment"),
                {"o": who.org_id, "m": message.id, "t": message.created_at, "u": who.user_id,
                 "r": rating, "why": reason, "c": comment.value if comment else None},
            )  # fmt: skip

    @staticmethod
    async def _insert(  # noqa: PLR0913 - one row's columns
        conn: AsyncConnection,
        *,
        who: Requester,
        chat_id: UUID,
        role: str,
        body: str | None,
        request_id: UUID | None,
        reply: AssistantReply | None = None,
    ) -> MessageRef:
        result = await conn.execute(
            sql("INSERT INTO conversation.message (org_id, chat_id, user_id, role, text, status, "
                 "refusal_reason, model, latency_ms, first_token_ms, request_id, question_flagged) "
                 "VALUES (:o, :c, "
                 ":u, :role, :body, :st, :rr, :m, :lat, :ftt, :req, :flag) "
                 "RETURNING id, created_at"),
            {"o": who.org_id, "c": chat_id, "u": who.user_id, "role": role, "body": body,
             "st": reply.status if reply else None,
             "rr": reply.refusal_reason if reply else None,
             "m": reply.model if reply else None, "lat": reply.latency_ms if reply else None,
             "ftt": reply.first_token_ms if reply else None, "req": request_id,
             "flag": reply is not None and reply.question_flagged},
        )  # fmt: skip
        row = result.one()
        return MessageRef(row.id, row.created_at)


async def _touch(conn: AsyncConnection, chat_id: UUID) -> None:
    """Move the chat to the top of recents: the updated_at trigger fires on any update."""
    await conn.execute(sql("UPDATE conversation.chat SET pinned = pinned WHERE id = :c"),
                       {"c": chat_id})  # fmt: skip


async def _own_chat(conn: AsyncConnection, chat_id: UUID) -> None:
    found = await conn.execute(
        sql("SELECT 1 FROM conversation.chat WHERE id = :c AND deleted_at IS NULL"), {"c": chat_id}
    )
    if found.first() is None:
        raise LookupError("chat not found for this user")
