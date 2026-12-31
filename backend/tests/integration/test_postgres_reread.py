"""An owner's re-read (KN-06) from the queue to the passages, on real Postgres and through the
adapters the worker uses: what people search changes in place, or not at all."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import text

from tests.integration import test_postgres_held_ingestion as held_tests
from tests.integration.test_postgres_held_ingestion import World, sha
from utinix.api.lens_adapters import Publications, VaultChunkStore, VaultJobStore
from utinix.lens.api import (
    Embedding,
    IngestionDeps,
    IngestionJob,
    JobState,
    default_registry,
    ingest_object,
)
from utinix.lens.fakes import FakeAudit, FakeEmbedder, FakeMask, FakeObjectStore
from utinix.vault.api import (
    create_chunk_repository,
    create_ingestion_queue,
    create_knowledge_intake,
    create_object_store,
    create_reading_review,
)
from utinix.vault.ports import NewIngestionJob

pytestmark = pytest.mark.integration
world = held_tests.world  # the same fixture: one organisation, collection and family


class _Embedder(FakeEmbedder):
    """Vectors of the column's size; `during` runs while the file is being read."""

    def __init__(self, during: Callable[[], Awaitable[object]] | None) -> None:
        super().__init__()
        self._during = during

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        if self._during is not None:
            await self._during()
        return tuple(Embedding(dense=(1.0, *[0.0] * 1023), sparse={}) for _ in texts)


def order(title: str, day: str) -> str:
    fee = f"The fee is due on {day} every week for every consumer of the licensee. "
    return f"# {title}\n\n{fee * 6}"


async def queue(world: World, key: str) -> uuid.UUID:
    objects = create_object_store(world.api, world.org_id, world.tmp)
    ref = await objects.put(key.encode(), mime="text/markdown", privacy_class="ORG")
    job = NewIngestionJob(
        collection_id=world.collection, object_id=ref, idempotency_key=f"{key}-key",
        request_fingerprint=sha(key), doc_family_id="tariff", source_ext="md",
    )  # fmt: skip
    return (await create_ingestion_queue(world.api, world.org_id, held_tests.OWNER).create(job)).id


async def work(
    world: World,
    body: str,
    *,
    start: date | None = None,
    during: Callable[[], Awaitable[object]] | None = None,
) -> IngestionJob:
    """What the worker does with the next job, whose file reads as `body`."""
    publications, intake = Publications(), create_knowledge_intake(world.worker, world.org_id)
    jobs = VaultJobStore(
        create_ingestion_queue(world.worker, world.org_id), intake, worker="w1",
        publications=publications,
    )  # fmt: skip
    chunks = VaultChunkStore(
        create_chunk_repository(world.worker), intake, world.org_id,
        publications=publications, worker="w1",
    )  # fmt: skip
    job = await jobs.claim_pending()
    assert job is not None
    deps = IngestionDeps(
        objects=FakeObjectStore({job.object_ref: body.encode()}), mask=FakeMask(),
        embedder=_Embedder(during), chunks=chunks, jobs=jobs, audit=FakeAudit(),
        registry=default_registry(),
    )  # fmt: skip
    return await ingest_object(deps, replace(job, filename="order.md", effective_from=start))


def searched(world: World) -> list[tuple[int, str]]:
    """The version number and the day of each passage in force or to come."""
    with world.root.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT v.version_no, substring(k.content from 'due on (\\w+)') "
                "FROM knowledge.chunk k "
                "JOIN knowledge.document_version v ON v.id = k.document_version_id "
                "WHERE v.org_id = :o AND k.status = 'effective' ORDER BY 1"
            ),
            {"o": world.org_id},
        )
        return sorted({(int(row[0]), str(row[1])) for row in rows})


def superseded(world: World) -> object:
    return world.scalar(
        "SELECT count(*) FROM knowledge.chunk WHERE org_id = :o AND status = 'superseded'",
        o=world.org_id,
    )


def title(world: World) -> object:
    return world.scalar(
        "SELECT title FROM knowledge.document WHERE collection_id = :c", c=world.collection
    )


async def reread(world: World, job: uuid.UUID) -> None:
    await create_reading_review(world.api).reread(world.owner(), job)


async def test_a_reread_replaces_the_passages_and_the_title_in_the_same_version(
    world: World,
) -> None:
    job = await queue(world, "first")
    assert (await work(world, order("Tarlff order", "Mouday"))).state is JobState.SUCCEEDED
    await reread(world, job)
    assert (await work(world, order("Tariff order", "Monday"))).state is JobState.SUCCEEDED
    assert searched(world) == [(1, "Monday")]
    assert title(world) == "Tariff order"


async def test_a_reread_of_a_version_that_ended_meanwhile_changes_nothing(world: World) -> None:
    job = await queue(world, "first")
    await work(world, order("Order 2025", "Mouday"))
    await reread(world, job)

    async def newer() -> None:
        await queue(world, "newer")
        assert (await work(world, order("Order 2026", "Friday"))).state is JobState.SUCCEEDED

    result = await work(world, order("Order 2025 again", "Monday"), during=newer)
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.detail_code, result.failure.retryable) == ("version_ended", False)
    assert (2, "Friday") in searched(world)
    assert not {day for _, day in searched(world)} & {"Monday"}
    assert title(world) == "Order 2026"


async def test_a_reread_is_compared_with_its_own_version_only(world: World) -> None:
    """The version to come has the right text already; the one in force still has to get it."""
    job = await queue(world, "first")
    await work(world, order("Order", "Mouday"))
    later_job = await queue(world, "next")
    later = await work(world, order("Order", "Monday"), start=date(2090, 1, 1))
    assert later.state is JobState.SUCCEEDED
    await reread(world, job)
    assert (await work(world, order("Order", "Monday"))).state is JobState.SUCCEEDED
    assert searched(world) == [(1, "Monday"), (2, "Monday")]

    # Both hold that text now. Reading either again finds nothing to replace.
    for version in (1, 2):
        await reread(world, job)
        assert (await work(world, order("Order", "Monday"))).state is JobState.SUCCEEDED, version
        job = later_job
    assert superseded(world) == 1
