"""`FakeAttachmentRepository` keeps the rules the Postgres repository will enforce in step 2:
owner-only reads and writes (I-5), idempotency per ``(chat_id, sha256)`` so a retried upload
does not double-ingest, and status transitions only through the worker that claimed the row.

See ADR 0023 for the chat-attached documents flow and ``docs/playbook/madhan-weave-playbook.md``
for where this sits in the build order.
"""

from __future__ import annotations

import uuid
from uuid import UUID

import pytest

from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeAttachmentRepository
from utinix.vault.ports import (
    ATTACHMENT_MIME,
    MAX_ATTACHMENT_BYTES,
    NewAttachment,
    Requester,
    check_new_attachment,
)

ALICE = Requester(org_id=uuid.uuid4(), user_id=uuid.uuid4())
BOB = Requester(org_id=ALICE.org_id, user_id=uuid.uuid4())
WORKER = "lens-worker-1"
RIVAL = "lens-worker-2"

SHA_A = "a" * 64
SHA_B = "b" * 64


def _pdf(chat_id: UUID, *, sha256: str = SHA_A, size: int = 1234) -> NewAttachment:
    return NewAttachment(
        chat_id=chat_id,
        filename=MaskedText("company-policy.pdf"),
        kind="pdf",
        mime=ATTACHMENT_MIME["pdf"],
        size_bytes=size,
        sha256=sha256,
        object_id=uuid.uuid4(),
    )


async def test_create_returns_a_pending_row_the_owner_can_read_back() -> None:
    repo = FakeAttachmentRepository()
    chat = uuid.uuid4()

    row = await repo.create(ALICE, _pdf(chat))

    assert row.status == "pending"
    assert row.chunk_count is None
    assert row.error_code is None
    fetched = await repo.get(ALICE, chat, row.id)
    assert fetched is not None
    assert fetched.filename.value == "company-policy.pdf"


async def test_another_user_cannot_see_the_row() -> None:
    repo = FakeAttachmentRepository()
    chat = uuid.uuid4()
    row = await repo.create(ALICE, _pdf(chat))

    assert await repo.get(BOB, chat, row.id) is None
    assert await repo.list_for_chat(BOB, chat) == []
    assert await repo.delete(BOB, chat, row.id) is False


async def test_the_same_sha_uploaded_twice_into_one_chat_returns_the_same_row() -> None:
    repo = FakeAttachmentRepository()
    chat = uuid.uuid4()

    first = await repo.create(ALICE, _pdf(chat, sha256=SHA_A))
    second = await repo.create(ALICE, _pdf(chat, sha256=SHA_A))

    assert first.id == second.id
    assert await repo.list_for_chat(ALICE, chat) == [first]


async def test_the_same_sha_in_a_different_chat_is_a_different_row() -> None:
    repo = FakeAttachmentRepository()
    chat_a, chat_b = uuid.uuid4(), uuid.uuid4()

    one = await repo.create(ALICE, _pdf(chat_a, sha256=SHA_A))
    two = await repo.create(ALICE, _pdf(chat_b, sha256=SHA_A))

    assert one.id != two.id


async def test_chat_total_bytes_sums_live_rows_only() -> None:
    repo = FakeAttachmentRepository()
    chat = uuid.uuid4()

    a = await repo.create(ALICE, _pdf(chat, sha256=SHA_A, size=1000))
    b = await repo.create(ALICE, _pdf(chat, sha256=SHA_B, size=2500))

    assert await repo.chat_total_bytes(ALICE, chat) == 3500
    assert await repo.delete(ALICE, chat, a.id) is True
    assert await repo.chat_total_bytes(ALICE, chat) == 2500
    # BOB never had attachments in this chat.
    assert await repo.chat_total_bytes(BOB, chat) == 0
    # The fake keeps a tombstone so a late worker cannot resurrect what the owner removed.
    assert await repo.mark_ready(WORKER, a.id, chunk_count=5) is False
    assert b.id in {r.id for r in await repo.list_for_chat(ALICE, chat)}


async def test_pending_to_ready_needs_the_worker_that_claimed_the_row() -> None:
    repo = FakeAttachmentRepository()
    row = await repo.create(ALICE, _pdf(uuid.uuid4()))

    assert await repo.mark_ingesting(WORKER, row.id) is True
    # A second worker trying to claim the same row sees it is no longer pending.
    assert await repo.mark_ingesting(RIVAL, row.id) is False
    # Only the holder may finish it.
    assert await repo.mark_ready(RIVAL, row.id, chunk_count=7) is False
    assert await repo.mark_ready(WORKER, row.id, chunk_count=7) is True

    fetched = await repo.get(ALICE, row.chat_id, row.id)
    assert fetched is not None
    assert fetched.status == "ready"
    assert fetched.chunk_count == 7


async def test_mark_failed_records_the_error_code() -> None:
    repo = FakeAttachmentRepository()
    row = await repo.create(ALICE, _pdf(uuid.uuid4()))
    await repo.mark_ingesting(WORKER, row.id)

    assert await repo.mark_failed(WORKER, row.id, error_code="extract_empty") is True

    fetched = await repo.get(ALICE, row.chat_id, row.id)
    assert fetched is not None
    assert fetched.status == "failed"
    assert fetched.error_code == "extract_empty"


async def test_quarantine_does_not_require_the_claim_so_shield_can_block_a_pending_row() -> None:
    repo = FakeAttachmentRepository()
    row = await repo.create(ALICE, _pdf(uuid.uuid4()))

    assert await repo.mark_quarantined(WORKER, row.id, error_code="malware_hit") is True

    fetched = await repo.get(ALICE, row.chat_id, row.id)
    assert fetched is not None
    assert fetched.status == "quarantined"
    assert fetched.error_code == "malware_hit"


async def test_ready_is_terminal() -> None:
    repo = FakeAttachmentRepository()
    row = await repo.create(ALICE, _pdf(uuid.uuid4()))
    await repo.mark_ingesting(WORKER, row.id)
    await repo.mark_ready(WORKER, row.id, chunk_count=3)

    # A late failure write cannot drag the row out of ``ready``: the user has seen a
    # successful ingest and retrieval is already pointing at the chunks.
    assert await repo.mark_failed(WORKER, row.id, error_code="late_error") is False
    fetched = await repo.get(ALICE, row.chat_id, row.id)
    assert fetched is not None
    assert fetched.status == "ready"


async def test_check_new_attachment_refuses_bad_shape() -> None:
    chat = uuid.uuid4()

    with pytest.raises(ValueError, match="sha256"):
        check_new_attachment(_pdf(chat, sha256="not-a-digest"))
    with pytest.raises(ValueError, match="size_bytes"):
        check_new_attachment(_pdf(chat, size=0))
    with pytest.raises(ValueError, match="size_bytes"):
        check_new_attachment(_pdf(chat, size=MAX_ATTACHMENT_BYTES + 1))

    wrong_mime = NewAttachment(
        chat_id=chat,
        filename=MaskedText("x.pdf"),
        kind="pdf",
        mime="application/octet-stream",  # Shield must reject this before we see it
        size_bytes=100,
        sha256=SHA_A,
        object_id=uuid.uuid4(),
    )
    with pytest.raises(ValueError, match="does not match kind"):
        check_new_attachment(wrong_mime)


async def test_filename_must_be_masked_text() -> None:
    repo = FakeAttachmentRepository()
    bad = NewAttachment(
        chat_id=uuid.uuid4(),
        filename="raw-string.pdf",  # type: ignore[arg-type]
        kind="pdf",
        mime=ATTACHMENT_MIME["pdf"],
        size_bytes=100,
        sha256=SHA_A,
        object_id=uuid.uuid4(),
    )
    with pytest.raises(TypeError, match="MaskedText"):
        await repo.create(ALICE, bad)
