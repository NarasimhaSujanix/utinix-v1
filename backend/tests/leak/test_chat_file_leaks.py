"""Leak probe for chat files (the Lens file flow, migration 0027): a canary planted in one
person's chat file never reaches anyone else, through the store or through raw SQL as each
runtime role, so a missing policy shows up even if the store filtered by accident."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.connection_world import seed_org
from tests.integration.test_postgres_chat_files import (
    VEC,
    WORKER,
    new_attachment,
    seed_chat,
    seed_object,
)
from utinix.vault import api as vault
from utinix.vault.ports import ChatFileChunk, Requester

pytestmark = [pytest.mark.integration, pytest.mark.leak]

CANARY = "CANARY-7f3a9c leave encashment rule"


async def _plant(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> tuple[Requester, Requester, Requester, UUID]:
    org, (owner_id, colleague_id) = seed_org(migrated_engine, 2)
    other_org, (outsider_id,) = seed_org(migrated_engine, 1)
    owner = Requester(org, owner_id)
    chat = seed_chat(migrated_engine, org, owner_id)
    obj = seed_object(migrated_engine, org, owner_id, "9" * 64)
    row = await vault.create_attachment_repository(api_engine).create(
        owner, new_attachment(chat, obj, "9" * 64)
    )
    files = vault.create_chat_file_store(worker_engine, org)
    assert await files.claim_next(WORKER) is not None
    chunk = ChatFileChunk(0, CANARY, ("Leave",), 1, VEC)
    assert await files.store_chunks(WORKER, row.id, [chunk])
    assert await vault.create_attachment_repository(worker_engine).mark_ready(
        WORKER, row.id, chunk_count=1
    )
    return owner, Requester(org, colleague_id), Requester(other_org, outsider_id), chat


async def test_the_canary_reaches_its_owner_and_nobody_else(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    owner, colleague, outsider, chat = await _plant(migrated_engine, api_engine, worker_engine)
    files = vault.create_chat_file_store(api_engine)
    assert [h.content for h in await files.search(owner, chat, "leave encashment", VEC)] == [CANARY]
    for who in (colleague, outsider, Requester(owner.org_id, uuid4())):
        assert await files.search(who, chat, "leave encashment", VEC) == []
        assert await files.search(who, chat, "CANARY-7f3a9c", VEC) == []


async def test_raw_sql_as_the_api_sees_only_its_own_rows(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    _, colleague, outsider, _ = await _plant(migrated_engine, api_engine, worker_engine)
    for who in (colleague, outsider):
        async with api_engine.begin() as conn:
            await conn.execute(
                text("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
                {"o": who.org_id, "u": who.user_id},
            )
            rows = (
                await conn.execute(text("SELECT content FROM conversation.attachment_chunk"))
            ).all()
            assert all(CANARY not in r.content for r in rows)
    async with api_engine.begin() as conn:  # no request context at all: nothing
        rows = (await conn.execute(text("SELECT content FROM conversation.attachment_chunk"))).all()
        assert rows == []


async def test_the_worker_can_neither_read_nor_search(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    _, _, _, chat = await _plant(migrated_engine, api_engine, worker_engine)
    for query in (
        "SELECT content FROM conversation.attachment_chunk",
        "SELECT filename FROM conversation.attachment",
    ):
        async with worker_engine.begin() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(text(query))
    async with worker_engine.begin() as conn:
        with pytest.raises(DBAPIError):
            await conn.execute(
                text(
                    "SELECT * FROM conversation.search_attachment_chunks("
                    "CAST(:c AS uuid), 'leave', NULL, 5)"
                ),
                {"c": chat},
            )
