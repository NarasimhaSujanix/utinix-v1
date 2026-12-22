"""FakeIngestionQueue keeps the adapter's idempotency rule (#87)."""

from __future__ import annotations

import uuid
from dataclasses import replace

import pytest

from utinix.vault.fakes import (
    FakeChunkRepository,
    FakeIngestionQueue,
    FakeKnowledgeIntake,
    FakeRetrieval,
)
from utinix.vault.ports import IdempotencyKeyReusedError, NewIngestionJob


async def test_fake_queue_refuses_a_key_reused_for_another_request() -> None:
    queue = FakeIngestionQueue()
    first = NewIngestionJob(
        collection_id=uuid.uuid4(),
        object_id=uuid.uuid4(),
        idempotency_key="key-1",
        request_fingerprint="a" * 64,
        doc_family_id="pole-rules",
        source_ext="md",
    )
    created = await queue.create(first)
    assert (await queue.create(first)).id == created.id
    with pytest.raises(IdempotencyKeyReusedError):
        await queue.create(replace(first, request_fingerprint="b" * 64))


async def test_fake_object_exists_only_for_registered_ids() -> None:
    intake = FakeKnowledgeIntake(FakeChunkRepository(FakeRetrieval()), uuid.uuid4())
    known = uuid.uuid4()
    intake.objects.add(known)

    assert await intake.object_exists(known)
    assert not await intake.object_exists(uuid.uuid4())
