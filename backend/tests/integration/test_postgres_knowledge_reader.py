"""Migration 0032 on real Postgres: the collections and files an employee may see (#167).

The API login asks with the verified caller's groups. What is listed must be what search would
find for the same person (I-5): the tests never check a group in Python.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration import test_postgres_held_ingestion as held_tests
from tests.integration.test_postgres_held_ingestion import World, chunk, sha
from tests.integration.test_postgres_readings import GOOD, JAN, POOR, ingest, refuse
from utinix.contracts.text import MaskedText
from utinix.vault.api import (
    create_chunk_repository,
    create_ingestion_queue,
    create_knowledge_intake,
    create_knowledge_reader,
    create_object_store,
    create_reading_review,
    create_reading_store,
)
from utinix.vault.ports import Caller, JobCompletion, NewIngestionJob, ReadableDocument

pytestmark = pytest.mark.integration
world = held_tests.world  # one organisation; the collection "Tariffs" is for `field-staff`


def person(world: World, *groups: str, roles: tuple[str, ...] = ("member",)) -> Caller:
    return Caller(world.org_id, uuid.uuid4(), frozenset(roles), frozenset(groups))


async def files(world: World, caller: Caller) -> list[ReadableDocument]:
    found = await create_knowledge_reader(world.api).collection(caller, world.collection, 10)
    assert found is not None
    return found[1]


async def test_an_employee_sees_a_file_and_how_well_it_was_read(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    reader, staff = create_knowledge_reader(world.api), person(world, "field-staff")
    (collection,) = await reader.collections(staff)
    assert (collection.id, collection.name) == (world.collection, "Tariffs")
    assert (collection.documents, collection.owned) == (1, False)
    assert (collection.parts, collection.clean) == (4, 2)
    assert (collection.tables, collection.tables_clean) == (2, 1)
    (document,) = await files(world, staff)
    assert document.id == await world.document()
    assert (document.name, document.source_ext) == ("Tariff order", "pdf")
    assert (document.version_no, document.effective_from) == (1, JAN)
    assert (document.reading, document.accepted) == (POOR, False)


async def test_someone_outside_the_audience_sees_nothing(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    reader = create_knowledge_reader(world.api)
    everything = ("knowledge_owner", "platform_admin", "auditor")
    outsiders = (
        person(world, "finance"),
        person(world),
        person(world, "finance", roles=everything),  # a role is not a group: search says the same
        Caller(uuid.uuid4(), uuid.uuid4(), frozenset(), frozenset({"field-staff"})),
    )
    for caller in outsiders:
        assert await reader.collections(caller) == []
        assert await reader.collection(caller, world.collection, 10) is None


async def test_an_unknown_collection_looks_like_one_that_is_not_yours(world: World) -> None:
    reader = create_knowledge_reader(world.api)
    assert await reader.collection(person(world, "field-staff"), uuid.uuid4(), 10) is None


async def test_a_knowledge_owner_in_the_audience_is_told_so(world: World) -> None:
    owner = person(world, "field-staff", roles=("knowledge_owner",))
    (collection,) = await create_knowledge_reader(world.api).collections(owner)
    assert collection.owned
    assert (collection.documents, collection.parts) == (0, 0)


async def test_an_archived_collection_is_gone(world: World) -> None:
    await ingest(world, "tariff", JAN, GOOD)
    with world.root.begin() as conn:
        conn.execute(
            text("UPDATE knowledge.collection SET status = 'archived' WHERE id = :c"),
            {"c": world.collection},
        )
    reader, staff = create_knowledge_reader(world.api), person(world, "field-staff")
    assert await reader.collections(staff) == []
    assert await reader.collection(staff, world.collection, 10) is None


async def test_a_file_for_fewer_people_than_its_collection_is_not_named(world: World) -> None:
    await ingest(world, "tariff", JAN, GOOD)
    with world.root.begin() as conn:
        conn.execute(
            text("UPDATE knowledge.chunk SET audience = '{legal}' WHERE org_id = :o"),
            {"o": world.org_id},
        )
    staff = person(world, "field-staff")
    (collection,) = await create_knowledge_reader(world.api).collections(staff)
    assert (collection.documents, collection.parts) == (0, 0)
    assert await files(world, staff) == []
    # In the file's audience but not the collection's: the collection stays closed.
    assert await create_knowledge_reader(world.api).collections(person(world, "legal")) == []


async def test_a_file_waiting_for_an_owner_is_not_named(world: World) -> None:
    await world.hold("tariff 2026", "k-held")
    assert await files(world, person(world, "field-staff")) == []


async def test_a_refused_new_file_changes_nothing_for_a_reader(world: World) -> None:
    published = await ingest(world, "tariff", JAN, GOOD)
    await refuse(world, "bad scan", POOR)
    staff = person(world, "field-staff")
    (document,) = await files(world, staff)
    assert document.reading == GOOD
    # Nor does the refused file's name: people read the one in force.
    object_id = await create_object_store(world.api, world.org_id, world.tmp).put(
        b"other", mime="application/pdf", privacy_class="ORG",
        display_name=MaskedText("disciplinary note.pdf"),
    )  # fmt: skip
    await create_ingestion_queue(world.api, world.org_id, held_tests.OWNER).create(
        NewIngestionJob(
            collection_id=world.collection, object_id=object_id, idempotency_key="secret-key",
            request_fingerprint=sha("secret"), doc_family_id="tariff", source_ext="docx",
        )
    )  # fmt: skip
    (document,) = await files(world, staff)
    assert (document.name, document.source_ext) == ("Tariff order", "pdf")
    assert await create_reading_review(world.api).accept(world.owner(), published)
    (document,) = await files(world, staff)
    assert document.accepted


async def test_a_version_that_starts_later_is_not_shown_yet(world: World) -> None:
    await ingest(world, "tariff", JAN, GOOD)
    await ingest(world, "tariff 2030", datetime.now(UTC) + timedelta(days=30), POOR)
    (document,) = await files(world, person(world, "field-staff"))
    assert (document.version_no, document.reading) == (1, GOOD)


async def test_a_file_read_again_shows_the_new_reading(world: World) -> None:
    published = await ingest(world, "tariff", JAN, POOR)
    outcome, job = await create_reading_review(world.api).reread(world.owner(), published)
    assert outcome == "queued"
    assert job is not None
    claimed = await create_ingestion_queue(world.worker, world.org_id).claim("w1")
    assert claimed is not None
    assert claimed.replaces_version is not None
    await create_chunk_repository(world.worker).replace_chunks(
        world.org_id, claimed.replaces_version, [chunk("tariff, read again")],
        sha256=sha("tariff, read again"), reread=True, complete=JobCompletion(job, "w1", 1),
    )  # fmt: skip
    await create_reading_store(world.worker, world.org_id).save(job, GOOD)
    (document,) = await files(world, person(world, "field-staff"))
    assert (document.version_no, document.reading) == (1, GOOD)


async def test_a_file_without_a_reading_is_listed_without_one(world: World) -> None:
    await world.publish("read before Read Quality", JAN)
    staff = person(world, "field-staff")
    (document,) = await files(world, staff)
    assert (document.name, document.reading, document.accepted) == ("Tariff order", None, False)
    (collection,) = await create_knowledge_reader(world.api).collections(staff)
    assert (collection.documents, collection.parts) == (1, 0)


async def test_files_come_in_name_order_and_no_more_than_asked(world: World) -> None:
    intake = create_knowledge_intake(world.worker, world.org_id)
    for title in ("Circular 12", "annexure", "Bye-laws"):
        document = await intake.family_document(world.collection, title, title)
        await create_chunk_repository(world.worker).publish_version(
            world.org_id, document, [chunk(title)], JAN, sha256=sha(title)
        )
    reader, staff = create_knowledge_reader(world.api), person(world, "field-staff")
    found = await reader.collection(staff, world.collection, 2)
    assert found is not None
    assert found[0].documents == 3, "the count is of all of them"
    assert [d.name for d in found[1]] == ["annexure", "Bye-laws"]


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT 1 FROM knowledge.chunk",
        "SET LOCAL ROLE utinix_knowledge_reader",
    ],
)
async def test_the_api_gains_no_way_to_the_text(world: World, statement: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with world.api.begin() as conn:
            await conn.execute(text(statement))


def test_the_functions_owner_reads_no_text_and_cannot_log_in(world: World) -> None:
    allowed = world.scalar(
        "SELECT NOT rolcanlogin AND NOT rolbypassrls AND NOT rolsuper "
        "AND NOT has_column_privilege(rolname, 'knowledge.chunk', 'content', 'SELECT') "
        "AND NOT has_table_privilege(rolname, 'knowledge.clause', 'SELECT') "
        "AND NOT has_any_column_privilege(rolname, 'knowledge.chunk', 'UPDATE') "
        "FROM pg_roles WHERE rolname = 'utinix_knowledge_reader'"
    )
    assert allowed is True
