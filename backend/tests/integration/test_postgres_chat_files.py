"""`PostgresChatFileStore` on real Postgres (migration 0027, the Lens file flow):

- a file is claimed only once its scan has a verdict, and by one worker;
- only the worker holding the claim stores chunks; release and reap give it back;
- search returns the owner's own ready files only: another user, a deleted file or a file
  still being read gives nothing (I-5, in SQL); so does the outline, which lists a small
  file's chunks in order;
- the worker login cannot read chunks or files directly.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.connection_world import seed_org
from utinix.contracts.text import MaskedText
from utinix.vault import api as vault
from utinix.vault.ports import ATTACHMENT_MIME, ChatFileChunk, NewAttachment, Requester

pytestmark = pytest.mark.integration

WORKER, RIVAL = "lens-a", "lens-b"
VEC = tuple([1.0] + [0.0] * 1023)
OTHER = tuple([0.0, 1.0] + [0.0] * 1022)


def seed_chat(engine: Engine, org: UUID, user: UUID) -> UUID:
    with engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO conversation.chat (org_id, user_id, title) "
                "VALUES (:o, :u, 'Chat') RETURNING id"
            ),
            {"o": org, "u": user},
        ).scalar_one()


def seed_object(engine: Engine, org: UUID, user: UUID, sha: str, verdict: str = "clean") -> UUID:
    scanned = verdict != "pending"
    with engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, "
                "size_bytes, sniffed_mime, scan_status, scanned_at, scan_engine, privacy_class, "
                "created_by, display_name, scan_reason) VALUES (:o, :b, :k, :s, 100, "
                "'application/pdf', :v, CASE WHEN :scanned THEN now() END, "
                "CASE WHEN :scanned THEN 'clamav:1.4' END, 'PER', :u, 'notes.pdf', :r) "
                "RETURNING id"
            ),
            {
                "o": org,
                "b": "ut-user-files" if verdict == "clean" else "ut-quarantine",
                "k": f"sha256/{sha[:2]}/{sha[2:4]}/{sha}",
                "s": sha,
                "v": verdict,
                "scanned": scanned,
                "u": user,
                "r": "malware" if verdict == "blocked" else None,
            },
        ).scalar_one()


def new_attachment(chat: UUID, obj: UUID, sha: str) -> NewAttachment:
    return NewAttachment(
        chat_id=chat,
        filename=MaskedText("notes.pdf"),
        kind="pdf",
        mime=ATTACHMENT_MIME["pdf"],
        size_bytes=100,
        sha256=sha,
        object_id=obj,
    )


def _chunk(ordinal: int, content: str, vec: tuple[float, ...] = VEC) -> ChatFileChunk:
    return ChatFileChunk(
        ordinal=ordinal, content=content, breadcrumb=("Leave",), page=1, embedding=vec
    )


async def _ready_file(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> tuple[UUID, Requester, Requester, UUID, UUID]:
    org, (alice_id, bob_id) = seed_org(migrated_engine, 2)
    alice, bob = Requester(org, alice_id), Requester(org, bob_id)
    chat = seed_chat(migrated_engine, org, alice_id)
    obj = seed_object(migrated_engine, org, alice_id, "c" * 64)
    row = await vault.create_attachment_repository(api_engine).create(
        alice, new_attachment(chat, obj, "c" * 64)
    )
    files = vault.create_chat_file_store(worker_engine, org)
    claimed = await files.claim_next(WORKER)
    assert claimed is not None
    assert claimed.attachment_id == row.id
    assert await files.store_chunks(
        WORKER, row.id, [_chunk(0, "casual leave is twelve days"), _chunk(1, "tea", OTHER)]
    )
    worker_rows = vault.create_attachment_repository(worker_engine)
    assert await worker_rows.mark_ready(WORKER, row.id, chunk_count=2)
    return org, alice, bob, chat, row.id


async def test_the_owner_finds_their_file_and_nobody_else_does(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    _, alice, bob, chat, attachment = await _ready_file(migrated_engine, api_engine, worker_engine)
    files = vault.create_chat_file_store(api_engine)
    hits = await files.search(alice, chat, "casual leave", VEC, k=5)
    assert hits
    assert hits[0].attachment_id == attachment
    assert hits[0].content == "casual leave is twelve days"
    assert hits[0].filename.value == "notes.pdf"
    assert hits[0].page == 1
    assert hits[0].breadcrumb == ("Leave",)
    assert await files.search(bob, chat, "casual leave", VEC, k=5) == [], "I-5 in SQL"
    assert await files.search(alice, chat, "casual leave", VEC, k=0) == [], "fail closed"


async def test_the_outline_gives_the_owner_a_small_file_whole_in_order(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    _, alice, bob, chat, attachment = await _ready_file(migrated_engine, api_engine, worker_engine)
    files = vault.create_chat_file_store(api_engine)
    outline = await files.outline(alice, chat, 12)
    assert outline.ready
    assert [h.content for h in outline.chunks] == ["casual leave is twelve days", "tea"]
    assert {h.attachment_id for h in outline.chunks} == {attachment}
    assert outline.chunks[0].filename.value == "notes.pdf"
    too_many = await files.outline(alice, chat, 1)
    assert too_many.ready
    assert too_many.chunks == (), "more chunks than asked: none, only that one is ready"
    assert not (await files.outline(bob, chat, 12)).ready, "I-5 in SQL"
    assert not (await files.outline(alice, chat, 0)).ready, "fail closed"
    assert await vault.create_attachment_repository(api_engine).delete(alice, chat, attachment)
    assert not (await files.outline(alice, chat, 12)).ready, "a removed file is not ready"


async def test_a_deleted_file_is_not_searched(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    _, alice, _, chat, attachment = await _ready_file(migrated_engine, api_engine, worker_engine)
    assert await vault.create_attachment_repository(api_engine).delete(alice, chat, attachment)
    files = vault.create_chat_file_store(api_engine)
    assert await files.search(alice, chat, "casual leave", VEC) == []


def _chunks(engine: Engine, chat: UUID) -> int:
    """Counted as the table's owner, past row-level security: what is really kept."""
    with engine.begin() as c:
        return c.execute(
            text("SELECT count(*) FROM conversation.attachment_chunk WHERE chat_id = :c"),
            {"c": chat},
        ).scalar_one()


async def test_removing_a_file_deletes_only_its_own_chunks(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    _, alice, bob, chat, attachment = await _ready_file(migrated_engine, api_engine, worker_engine)
    *_, other_chat, _ = await _ready_file(migrated_engine, api_engine, worker_engine)
    rows = vault.create_attachment_repository(api_engine)
    assert not await rows.delete(bob, chat, attachment)
    assert _chunks(migrated_engine, chat) == 2, "a stranger removes nothing"
    assert await rows.delete(alice, chat, attachment)
    assert _chunks(migrated_engine, chat) == 0
    assert _chunks(migrated_engine, other_chat) == 2


async def test_removing_a_chat_deletes_its_files_and_their_chunks(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    _, alice, _, chat, _ = await _ready_file(migrated_engine, api_engine, worker_engine)
    assert await vault.create_chat_repository(api_engine).delete(alice, chat)
    assert _chunks(migrated_engine, chat) == 0
    assert await vault.create_attachment_repository(api_engine).list_for_chat(alice, chat) == []


async def test_a_file_removed_while_it_is_read_leaves_nothing_behind(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = seed_chat(migrated_engine, org, alice_id)
    rows = vault.create_attachment_repository(api_engine)
    files = vault.create_chat_file_store(worker_engine, org)
    reading, waiting = [
        await rows.create(
            alice,
            new_attachment(chat, seed_object(migrated_engine, org, alice_id, c * 64), c * 64),
        )
        for c in "ab"
    ]
    claimed = await files.claim_next(WORKER)
    assert claimed is not None
    assert claimed.attachment_id == reading.id != waiting.id
    assert await vault.create_chat_repository(api_engine).delete(alice, chat)
    assert not await files.store_chunks(WORKER, reading.id, [_chunk(0, "x")])
    assert await files.claim_next(WORKER) is None, "a removed chat's waiting file is not read"
    assert _chunks(migrated_engine, chat) == 0


async def test_a_file_is_claimed_only_after_its_scan_and_by_one_worker(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = seed_chat(migrated_engine, org, alice_id)
    obj = seed_object(migrated_engine, org, alice_id, "d" * 64, verdict="pending")
    row = await vault.create_attachment_repository(api_engine).create(
        alice, new_attachment(chat, obj, "d" * 64)
    )
    files = vault.create_chat_file_store(worker_engine, org)
    assert await files.claim_next(WORKER) is None, "never before the scan's verdict"
    with migrated_engine.begin() as c:
        c.execute(text("SET LOCAL ROLE utinix_worker"))
        c.execute(
            text("SELECT ops.set_request_context(:o, :u, '{}', '{scanner}')"),
            {"o": org, "u": uuid4()},
        )
        c.execute(
            text(
                "UPDATE storage.stored_object SET scan_status = 'clean', scanned_at = now(), "
                "scan_engine = 'clamav:1.4', bucket = 'ut-user-files' WHERE id = :id"
            ),
            {"id": obj},
        )
    claimed = await files.claim_next(WORKER)
    assert claimed is not None
    assert claimed.attachment_id == row.id
    assert claimed.kind == "pdf"
    assert await files.claim_next(RIVAL) is None
    assert not await files.store_chunks(RIVAL, row.id, [_chunk(0, "x")]), "not the rival's"
    assert not await files.release(RIVAL, row.id)
    assert await files.release(WORKER, row.id)
    again = await files.claim_next(RIVAL)
    assert again is not None
    assert again.attachment_id == row.id
    assert await files.reap(timedelta(minutes=5)) == 0, "a fresh claim is not reaped"
    with migrated_engine.begin() as c:
        c.execute(
            text(
                "UPDATE conversation.attachment SET locked_at = now() - interval '1 hour' "
                "WHERE id = :id"
            ),
            {"id": row.id},
        )
    assert await files.reap(timedelta(minutes=5)) == 1


async def test_another_organisations_worker_claims_nothing(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    chat = seed_chat(migrated_engine, org, alice_id)
    obj = seed_object(migrated_engine, org, alice_id, "e" * 64)
    await vault.create_attachment_repository(api_engine).create(
        Requester(org, alice_id), new_attachment(chat, obj, "e" * 64)
    )
    assert await vault.create_chat_file_store(worker_engine, uuid4()).claim_next(WORKER) is None


async def test_the_upload_is_found_only_for_the_person_who_made_it(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id, bob_id) = seed_org(migrated_engine, 2)
    obj = seed_object(migrated_engine, org, alice_id, "f" * 64, verdict="blocked")
    files = vault.create_chat_file_store(api_engine)
    found = await files.uploaded_file(Requester(org, alice_id), obj)
    assert found is not None
    assert found.sha256 == "f" * 64
    assert found.blocked
    assert found.mime == "application/pdf"
    assert found.display_name.value == "notes.pdf"
    assert await files.uploaded_file(Requester(org, bob_id), obj) is None


async def test_the_worker_login_cannot_read_chunks(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    await _ready_file(migrated_engine, api_engine, worker_engine)
    async with worker_engine.begin() as conn:
        with pytest.raises(DBAPIError):
            await conn.execute(text("SELECT content FROM conversation.attachment_chunk"))


def test_chat_files_split_words_like_knowledge_search(migrated_engine: Engine) -> None:
    """ADR 0034 (#612): the stored passages and the query both go through
    `knowledge.lexical_text()`, so a danda or Urdu full stop splits words in any locale."""
    with migrated_engine.connect() as conn:
        column = conn.execute(
            text(
                "SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d "
                "JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum "
                "WHERE d.adrelid = 'conversation.attachment_chunk'::regclass "
                "AND a.attname = 'content_tsv'"
            )
        ).scalar_one()
        search = conn.execute(
            text(
                "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
                "WHERE p.oid = 'conversation.search_attachment_chunks'::regproc"
            )
        ).scalar_one()
    assert "knowledge.lexical_text(content)" in column
    assert "knowledge.lexical_text(coalesce(p_query, ''))" in search
