"""Migration 0039 on real Postgres: Read Quality for everyone who may read a document.

A reader has no role, only groups. `knowledge.published_readings()` gives the counts of the
version in force, to anyone in the collection's audience and to nobody else; the page numbers,
problem codes and who accepted a reading stay with the owners (0036).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from tests.integration import test_postgres_held_ingestion as held_tests
from tests.integration.test_postgres_held_ingestion import World, chunk, sha
from tests.integration.test_postgres_readings import GOOD, JAN, POOR, ingest, refuse
from utinix.vault.api import (
    create_chunk_repository,
    create_ingestion_queue,
    create_knowledge_intake,
    create_knowledge_reader,
    create_object_store,
    create_reading_review,
    create_reading_store,
)
from utinix.vault.ports import (
    Caller,
    JobCompletion,
    NewIngestionJob,
    PublishedReading,
    Reading,
)

pytestmark = pytest.mark.integration
world = held_tests.world  # one organisation, one collection for `field-staff`, one family

POOR_NUMBERS = PublishedReading(parts=4, clean=2, tables=2, tables_clean=1, to_check=2)
GOOD_NUMBERS = PublishedReading(parts=4, clean=4, tables=2, tables_clean=2, to_check=0)
FUNCTION = "SELECT * FROM knowledge.published_readings(:c)"


def reader(world: World, *groups: str, roles: tuple[str, ...] = ()) -> Caller:
    return Caller(world.org_id, uuid.uuid4(), frozenset(roles), frozenset(groups))


async def reading(world: World, caller: Caller | None = None) -> PublishedReading | None:
    """The one document's reading as `caller` (a member of the audience when not given)."""
    store = create_knowledge_reader(world.api)
    found = await store.documents(caller or reader(world, "field-staff"), world.collection)
    assert found is not None
    (document,) = found
    return document.reading


async def rows(
    world: World, org: uuid.UUID, groups: list[str], roles: list[str]
) -> list[dict[str, object]]:
    """What the function itself answers to the API login under this request context."""
    async with world.api.begin() as conn:
        await conn.execute(
            text("SELECT ops.set_request_context(:o, :u, :g, :r)"),
            {"o": org, "u": uuid.uuid4(), "g": groups, "r": roles},
        )
        found = await conn.execute(text(FUNCTION), {"c": world.collection})
        return [dict(row) for row in found.mappings()]


async def ingest_other(world: World, family: str, title: str, counts: Reading) -> None:
    """A second document of the collection: a job of another family, published with a reading."""
    object_id = await create_object_store(world.api, world.org_id, world.tmp).put(
        family.encode(), mime="application/pdf", privacy_class="ORG"
    )
    job = await create_ingestion_queue(world.api, world.org_id, held_tests.OWNER).create(
        NewIngestionJob(
            collection_id=world.collection, object_id=object_id, idempotency_key=family,
            request_fingerprint=sha(family), doc_family_id=family, source_ext="pdf",
        )
    )  # fmt: skip
    claimed = await create_ingestion_queue(world.worker, world.org_id).claim("w1")
    assert claimed is not None
    assert claimed.id == job.id
    document = await create_knowledge_intake(world.worker, world.org_id).family_document(
        world.collection, family, title
    )
    await create_chunk_repository(world.worker).publish_version(
        world.org_id, document, [chunk(family)], JAN, sha256=sha(family),
        complete=JobCompletion(job.id, "w1", 1),
    )  # fmt: skip
    await create_reading_store(world.worker, world.org_id).save(job.id, counts)


async def test_a_reader_gets_the_counts_of_the_version_in_force(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    assert await reading(world) == POOR_NUMBERS


async def test_each_document_gets_its_own_reading(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    await ingest_other(world, "supply", "Supply code", GOOD)
    store = create_knowledge_reader(world.api)
    found = await store.documents(reader(world, "field-staff"), world.collection) or []
    assert {d.title: d.reading for d in found} == {
        "Tariff order": POOR_NUMBERS,
        "Supply code": GOOD_NUMBERS,
    }


async def test_a_document_filed_without_a_reading_has_none(world: World) -> None:
    await world.publish("tariff", JAN)  # as one filed before 0036
    assert await reading(world) is None


async def test_an_accepted_reading_has_nothing_left_to_check(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    assert await create_reading_review(world.api).accept(world.owner(), job)
    assert await reading(world) == PublishedReading(4, 2, 2, 1, to_check=0)


async def test_a_refused_newer_file_does_not_change_it(world: World) -> None:
    await ingest(world, "tariff", JAN, GOOD)
    await refuse(world, "bad scan", POOR)
    assert await reading(world) == GOOD_NUMBERS


async def test_a_file_that_is_not_in_force_yet_does_not_change_it(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    await ingest(world, "tariff 2027", datetime.now(UTC) + timedelta(days=30), GOOD)
    assert await reading(world) == POOR_NUMBERS


async def test_a_newer_version_in_force_brings_its_own_reading(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    await ingest(world, "tariff 2026", JAN + timedelta(days=30), GOOD)
    assert await reading(world) == GOOD_NUMBERS


async def test_reading_the_file_again_replaces_the_counts(world: World) -> None:
    job = await ingest(world, "tarjff", JAN, POOR)
    outcome, new_job = await create_reading_review(world.api).reread(world.owner(), job)
    assert outcome == "queued"
    assert new_job is not None
    claimed = await create_ingestion_queue(world.worker, world.org_id).claim("w1")
    assert claimed is not None
    assert claimed.replaces_version is not None
    assert await reading(world) == POOR_NUMBERS, "the old reading stands until the new one is in"
    await create_chunk_repository(world.worker).replace_chunks(
        world.org_id, claimed.replaces_version, [chunk("tariff")], sha256=sha("tariff"),
        complete=JobCompletion(new_job, "w1", 1), reread=True,
    )  # fmt: skip
    await create_reading_store(world.worker, world.org_id).save(new_job, GOOD)
    assert await reading(world) == GOOD_NUMBERS


async def test_roles_give_a_reader_no_more_and_no_less(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    owner = reader(world, "field-staff", roles=("knowledge_owner",))
    assert await reading(world, owner) == POOR_NUMBERS
    outside = reader(world, "billing", roles=("knowledge_owner", "platform_admin"))
    assert await create_knowledge_reader(world.api).documents(outside, world.collection) is None


async def test_the_function_answers_only_the_audience_of_the_organisation(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    assert len(await rows(world, world.org_id, ["field-staff", "billing"], [])) == 1
    owner_roles = ["knowledge_owner", "platform_admin", "auditor"]
    assert await rows(world, world.org_id, ["billing"], owner_roles) == []
    assert await rows(world, world.org_id, [], owner_roles) == []
    assert await rows(world, uuid.uuid4(), ["field-staff"], owner_roles) == []


async def test_the_function_answers_nothing_without_a_request_context(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    async with world.api.begin() as conn:
        for collection in (world.collection, None):
            found = await conn.execute(text(FUNCTION), {"c": collection})
            assert found.all() == []
        await conn.execute(
            text("SELECT ops.set_request_context(:o, :u, '{field-staff}', '{}')"),
            {"o": world.org_id, "u": uuid.uuid4()},
        )
        assert (await conn.execute(text(FUNCTION), {"c": None})).all() == []


async def test_an_archived_collection_answers_nothing(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    with world.root.begin() as conn:
        conn.execute(
            text("UPDATE knowledge.collection SET status = 'archived' WHERE id = :c"),
            {"c": world.collection},
        )
    assert await rows(world, world.org_id, ["field-staff"], []) == []


async def test_only_counts_leave_the_function(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    (row,) = await rows(world, world.org_id, ["field-staff"], [])
    assert set(row) == {"document_id", "parts", "clean", "tables", "tables_clean", "to_check"}


async def test_a_reader_still_cannot_read_the_report_or_the_jobs(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    async with world.api.begin() as conn:
        await conn.execute(
            text("SELECT ops.set_request_context(:o, :u, '{field-staff}', '{}')"),
            {"o": world.org_id, "u": uuid.uuid4()},
        )
        for table in ("read_report", "ingestion_job"):
            seen = await conn.execute(text(f"SELECT count(*) FROM knowledge.{table}"))  # noqa: S608 - constant names
            assert seen.scalar_one() == 0, table
