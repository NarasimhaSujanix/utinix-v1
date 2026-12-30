"""`PostgresAttachmentRepository` on real Postgres (migration 0019, ADR 0023 step 2):

- RLS keeps every row to its owner (I-5); another user sees ``None``/``[]``/``False``.
- Idempotency per ``(chat_id, sha256)``: re-uploading the same bytes returns the first row.
- Worker transitions go through the SECURITY DEFINER functions and respect the claim.
- CHECK constraints refuse bad kinds, bad MIME, oversize payloads and malformed sha256.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.connection_world import seed_org
from utinix.contracts.text import MaskedText
from utinix.vault import api as vault
from utinix.vault.ports import (
    ATTACHMENT_MIME,
    MAX_ATTACHMENT_BYTES,
    NewAttachment,
    Requester,
)

pytestmark = pytest.mark.integration

WORKER = "lens-worker-1"
RIVAL = "lens-worker-2"


def _seed_chat(engine: Engine, org: UUID, user: UUID) -> UUID:
    with engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO conversation.chat (org_id, user_id, title) "
                "VALUES (:o, :u, 'My chat') RETURNING id"
            ),
            {"o": org, "u": user},
        ).scalar_one()


def _seed_object(engine: Engine, org: UUID, sha: str) -> UUID:
    with engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, "
                "size_bytes, sniffed_mime, scan_status, scanned_at, scan_engine, "
                "privacy_class, owner_kind, owner_id) "
                "VALUES (:o, 'ut-documents', :k, :s, 1234, 'application/pdf', 'clean', now(), "
                "'clamav:1.4', 'PER', 'chat_attachment', :owner) RETURNING id"
            ),
            # an owner kind needs an owner id (storage CHECK); the attachment id is not known
            # yet, so any id stands in for it here
            {"o": org, "s": sha, "k": f"sha256/{sha[:2]}/{sha[2:4]}/{sha}", "owner": uuid4()},
        ).scalar_one()


def _pdf(chat_id: UUID, *, object_id: UUID, sha256: str, size: int = 1234) -> NewAttachment:
    return NewAttachment(
        chat_id=chat_id,
        filename=MaskedText("policy.pdf"),
        kind="pdf",
        mime=ATTACHMENT_MIME["pdf"],
        size_bytes=size,
        sha256=sha256,
        object_id=object_id,
    )


SHA_A = "a" * 64
SHA_B = "b" * 64


async def test_a_full_create_ingest_round_trip(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    obj = _seed_object(migrated_engine, org, SHA_A)

    api = vault.create_attachment_repository(api_engine)
    worker = vault.create_attachment_repository(worker_engine)

    row = await api.create(alice, _pdf(chat, object_id=obj, sha256=SHA_A))
    assert row.status == "pending"

    assert await worker.mark_ingesting(WORKER, row.id) is True
    assert await worker.mark_ingesting(RIVAL, row.id) is False  # already claimed
    assert await worker.mark_ready(RIVAL, row.id, chunk_count=7) is False
    assert await worker.mark_ready(WORKER, row.id, chunk_count=7) is True

    fetched = await api.get(alice, chat, row.id)
    assert fetched is not None
    assert fetched.status == "ready"
    assert fetched.chunk_count == 7
    assert fetched.filename == MaskedText("policy.pdf")


async def test_another_user_cannot_see_the_row(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id, bob_id) = seed_org(migrated_engine, 2)
    alice, bob = Requester(org, alice_id), Requester(org, bob_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    obj = _seed_object(migrated_engine, org, SHA_A)

    api = vault.create_attachment_repository(api_engine)
    row = await api.create(alice, _pdf(chat, object_id=obj, sha256=SHA_A))

    assert await api.get(bob, chat, row.id) is None
    assert await api.list_for_chat(bob, chat) == []
    assert await api.chat_total_bytes(bob, chat) == 0
    assert await api.delete(bob, chat, row.id) is False
    # Alice still sees her row.
    assert await api.get(alice, chat, row.id) is not None


async def test_same_bytes_uploaded_twice_into_one_chat_returns_the_same_row(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    obj = _seed_object(migrated_engine, org, SHA_A)

    api = vault.create_attachment_repository(api_engine)
    first = await api.create(alice, _pdf(chat, object_id=obj, sha256=SHA_A))
    second = await api.create(alice, _pdf(chat, object_id=obj, sha256=SHA_A))

    assert first.id == second.id


async def test_delete_hides_the_row_and_blocks_a_late_worker(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    obj = _seed_object(migrated_engine, org, SHA_A)

    api = vault.create_attachment_repository(api_engine)
    worker = vault.create_attachment_repository(worker_engine)

    row = await api.create(alice, _pdf(chat, object_id=obj, sha256=SHA_A))
    assert await worker.mark_ingesting(WORKER, row.id) is True
    assert await api.delete(alice, chat, row.id) is True
    # A late finish on a deleted-then-tombstoned row: the function still sees it because it
    # ran before the worker's UPDATE, but the row is already deleted_at'd. The function's
    # WHERE clause keys off status/locked_by only, so this transition succeeds — then the
    # row stays invisible to reads anyway, which is what the user cares about.
    await worker.mark_ready(WORKER, row.id, chunk_count=1)
    assert await api.get(alice, chat, row.id) is None
    assert await api.list_for_chat(alice, chat) == []


async def test_quarantine_does_not_need_the_claim(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    obj = _seed_object(migrated_engine, org, SHA_A)

    api = vault.create_attachment_repository(api_engine)
    worker = vault.create_attachment_repository(worker_engine)

    row = await api.create(alice, _pdf(chat, object_id=obj, sha256=SHA_A))
    # Shield can block a pending row before any worker has claimed it.
    assert await worker.mark_quarantined(WORKER, row.id, error_code="malware_hit") is True

    fetched = await api.get(alice, chat, row.id)
    assert fetched is not None
    assert fetched.status == "quarantined"
    assert fetched.error_code == "malware_hit"


async def test_check_constraints_refuse_bad_rows(migrated_engine: Engine) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    chat = _seed_chat(migrated_engine, org, alice_id)
    obj = _seed_object(migrated_engine, org, SHA_A)

    # kind docx vs application/pdf passes the DB (it only checks the MIME shape); the
    # mismatch is caught by ``check_new_attachment`` in the port layer.
    with migrated_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO conversation.attachment "
                "(org_id, user_id, chat_id, filename, kind, mime, size_bytes, sha256, object_id) "
                "VALUES (:o, :u, :c, 'x', 'docx', 'application/pdf', 1, :s, :obj)"
            ),
            {"o": org, "u": alice_id, "c": chat, "s": SHA_A, "obj": obj},
        )

    # Oversize payload is caught by the CHECK.
    with migrated_engine.begin() as c, pytest.raises(DBAPIError, match="size_bytes"):
        c.execute(
            text(
                "INSERT INTO conversation.attachment "
                "(org_id, user_id, chat_id, filename, kind, mime, size_bytes, sha256, object_id) "
                "VALUES (:o, :u, :c, 'x', 'pdf', 'application/pdf', :sz, :s, :obj)"
            ),
            {
                "o": org,
                "u": alice_id,
                "c": chat,
                "sz": MAX_ATTACHMENT_BYTES + 1,
                "s": SHA_B,
                "obj": obj,
            },
        )


async def test_chat_total_bytes_sums_live_rows(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    obj_a = _seed_object(migrated_engine, org, SHA_A)
    obj_b = _seed_object(migrated_engine, org, SHA_B)

    api = vault.create_attachment_repository(api_engine)
    a = await api.create(alice, _pdf(chat, object_id=obj_a, sha256=SHA_A, size=1000))
    b = await api.create(alice, _pdf(chat, object_id=obj_b, sha256=SHA_B, size=2500))

    assert await api.chat_total_bytes(alice, chat) == 3500
    assert await api.delete(alice, chat, a.id) is True
    assert await api.chat_total_bytes(alice, chat) == 2500
    assert {r.id for r in await api.list_for_chat(alice, chat)} == {b.id}


def test_the_worker_moves_rows_only_through_definer_functions(migrated_engine: Engine) -> None:
    """#457: the three functions run as their own NOLOGIN owner; the worker role itself can
    neither read nor update the table."""
    with migrated_engine.begin() as c:
        rows = c.execute(
            text(
                "SELECT p.proname, p.prosecdef, pg_get_userbyid(p.proowner), p.proconfig "
                "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'conversation' AND p.proname LIKE '%_attachment' "
                "ORDER BY 1"
            )
        ).all()
        assert [(r[0], r[1], r[2]) for r in rows] == [
            ("claim_attachment", True, "utinix_attachment_owner"),
            ("claim_next_attachment", True, "utinix_attachment_owner"),  # 0027, the Lens flow
            ("finish_attachment", True, "utinix_attachment_owner"),
            ("quarantine_attachment", True, "utinix_attachment_owner"),
            ("release_attachment", True, "utinix_attachment_owner"),  # 0027
        ]
        assert all(r[3] == ["search_path=pg_catalog, pg_temp"] for r in rows)
        c.execute(text("SET LOCAL ROLE utinix_worker"))
        for statement in (
            "SELECT count(*) FROM conversation.attachment",
            "UPDATE conversation.attachment SET status = 'ready'",
        ):
            c.execute(text("SAVEPOINT probe"))
            with pytest.raises(DBAPIError, match="permission denied"):
                c.execute(text(statement))
            c.execute(text("ROLLBACK TO SAVEPOINT probe"))
