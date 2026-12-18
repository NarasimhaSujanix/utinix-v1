"""#87: one idempotency key, two different requests. The second must be refused, never
answered with the first job (which would silently drop its document)."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import create_ingestion_queue, create_object_store
from utinix.vault.ports import IdempotencyKeyReusedError, IngestionJobRow, NewIngestionJob

pytestmark = pytest.mark.integration

OWNER = ("knowledge_owner",)


@pytest.fixture
def org(migrated_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    org_id, collection = uuid.uuid4(), uuid.uuid4()
    with migrated_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                 "default_audience) VALUES (:c, :o, 'Safety', 'ORG', '{field-staff}')"),
            {"c": collection, "o": org_id},
        )  # fmt: skip
    return org_id, collection


def job(collection: uuid.UUID, object_id: uuid.UUID, key: str, body: str) -> NewIngestionJob:
    return NewIngestionJob(
        collection_id=collection,
        object_id=object_id,
        idempotency_key=key,
        request_fingerprint=body,
        doc_family_id="pole-rules",
        source_ext="md",
        max_attempts=4,
    )


async def test_racing_requests_with_one_key_never_drop_a_document(
    api_engine: AsyncEngine, org: tuple[uuid.UUID, uuid.UUID], tmp_path: Path
) -> None:
    org_id, collection = org
    objects = create_object_store(api_engine, org_id, tmp_path)
    first = await objects.put(b"# Rules A\n", mime="text/markdown", privacy_class="ORG")
    second = await objects.put(b"# Rules B\n", mime="text/markdown", privacy_class="ORG")
    queue = create_ingestion_queue(api_engine, org_id, OWNER)
    for round_ in range(8):  # several rounds so at least some truly overlap
        key = f"race-{round_}"
        results = await asyncio.gather(
            queue.create(job(collection, first, key, "a" * 64)),
            queue.create(job(collection, second, key, "b" * 64)),
            return_exceptions=True,
        )
        won = [r for r in results if isinstance(r, IngestionJobRow)]
        refused = [r for r in results if isinstance(r, IdempotencyKeyReusedError)]
        assert (len(won), len(refused)) == (1, 1), results
        stored = await queue.find_by_key(key)
        assert stored is not None
        assert stored.id == won[0].id


async def test_the_same_request_replayed_or_raced_gets_the_same_job(
    api_engine: AsyncEngine, org: tuple[uuid.UUID, uuid.UUID], tmp_path: Path
) -> None:
    org_id, collection = org
    objects = create_object_store(api_engine, org_id, tmp_path)
    object_id = await objects.put(b"# Rules\n", mime="text/markdown", privacy_class="ORG")
    queue = create_ingestion_queue(api_engine, org_id, OWNER)
    same = job(collection, object_id, "same-1", "c" * 64)
    rows = await asyncio.gather(*(queue.create(same) for _ in range(4)))
    assert len({r.id for r in rows}) == 1
    assert (await queue.create(same)).id == rows[0].id
