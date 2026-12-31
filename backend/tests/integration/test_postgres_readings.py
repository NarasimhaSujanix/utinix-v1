"""Migration 0036 on real Postgres: how well each file was read, and an owner's answer.

The worker login saves, the API login reads and answers. Row-level security and the SECURITY
DEFINER functions are the authority: the tests never pre-check a role in Python.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.integration import test_postgres_held_ingestion as held_tests
from tests.integration.test_postgres_held_ingestion import World, chunk, sha
from utinix.contracts.text import MaskedText
from utinix.vault.api import (
    create_chunk_repository,
    create_held_review,
    create_ingestion_queue,
    create_object_store,
    create_reading_review,
    create_reading_store,
)
from utinix.vault.ports import (
    Caller,
    JobCompletion,
    NewIngestionJob,
    Reading,
    ReadingConcern,
    VersionChangedError,
)

pytestmark = pytest.mark.integration
world = held_tests.world  # the same fixture: one organisation, collection and family

JAN = datetime(2026, 1, 1, tzinfo=UTC)
GOOD = Reading("typed", 4, 4, 4, tables=2, tables_clean=2, scripts=("latin",))
POOR = Reading(
    "scanned", 4, 4, 2, tables=2, tables_clean=1, scripts=("devanagari", "latin"),
    concerns=(ReadingConcern(2, "unsure"), ReadingConcern(3, "table_numbers")),
)  # fmt: skip


async def ingest(world: World, content: str, start: datetime, reading: Reading) -> uuid.UUID:
    """A job of the family that published `content` and reported `reading`."""
    job = await world.running_job(content)
    await create_chunk_repository(world.worker).publish_version(
        world.org_id, await world.document(), [chunk(content)], start, sha256=sha(content),
        complete=JobCompletion(job, "w1", 1),
    )  # fmt: skip
    await create_reading_store(world.worker, world.org_id).save(job, reading)
    return job


async def refuse(world: World, key: str, reading: Reading | None) -> uuid.UUID:
    """A job of the family that was refused."""
    job = await world.running_job(key)
    queue = create_ingestion_queue(world.worker, world.org_id)
    assert await queue.quarantine(job, "w1", error_code="low_quality", detail="ocr_quality")
    if reading is not None:
        await create_reading_store(world.worker, world.org_id).save(job, reading)
    return job


async def test_the_reading_of_a_document_comes_back_as_it_was_saved(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    review = create_reading_review(world.api)
    (document,) = await review.documents(world.owner(), world.collection, 10) or []
    assert (document.reading, document.reading_job, document.accepted_at) == (POOR, job, None)
    assert (document.title, document.version_no, document.in_force) == ("Tariff order", 1, True)
    assert (document.job.id, document.job.status) == (job, "done")
    (collection,) = await review.collections(world.owner())
    assert (collection.name, collection.documents, collection.to_check) == ("Tariffs", 1, 1)
    assert (collection.parts, collection.clean) == (4, 2)
    assert (collection.tables, collection.tables_clean) == (2, 1)


async def test_the_newest_files_masked_name_comes_with_it(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    review = create_reading_review(world.api)
    (document,) = await review.documents(world.owner(), world.collection, 10) or []
    assert document.file_name is None
    object_id = await create_object_store(world.api, world.org_id, world.tmp).put(
        b"rescan", mime="image/jpeg", privacy_class="ORG",
        display_name=MaskedText("site visit [PHONE].jpg"),
    )  # fmt: skip
    await create_ingestion_queue(world.api, world.org_id, held_tests.OWNER).create(
        NewIngestionJob(
            collection_id=world.collection, object_id=object_id, idempotency_key="rescan-key",
            request_fingerprint=sha("rescan"), doc_family_id="tariff", source_ext="jpg",
        )
    )  # fmt: skip
    (document,) = await review.documents(world.owner(), world.collection, 10) or []
    assert document.file_name == "site visit [PHONE].jpg"
    assert document.reading == POOR


async def test_a_refused_new_file_does_not_hide_the_reading_people_search(world: World) -> None:
    published = await ingest(world, "tariff", JAN, GOOD)
    refused = await refuse(world, "bad scan", POOR)
    review = create_reading_review(world.api)
    (document,) = await review.documents(world.owner(), world.collection, 10) or []
    assert (document.job.id, document.job.status) == (refused, "quarantined")
    assert (document.reading, document.reading_job) == (GOOD, published)


async def test_a_refused_file_never_stands_for_a_version_without_a_reading(world: World) -> None:
    await world.publish("tariff", JAN)  # as one filed before 0036: no reading of it
    await refuse(world, "bad scan", POOR)
    review = create_reading_review(world.api)
    (document,) = await review.documents(world.owner(), world.collection, 10) or []
    assert (document.in_force, document.reading, document.reading_job) == (True, None, None)
    assert (await review.collections(world.owner()))[0].to_check == 0


async def test_a_file_that_is_not_in_force_yet_does_not_hide_the_one_that_is(world: World) -> None:
    published = await ingest(world, "tariff", JAN, POOR)
    await ingest(world, "tariff 2027", datetime.now(UTC) + timedelta(days=30), GOOD)
    review = create_reading_review(world.api)
    (document,) = await review.documents(world.owner(), world.collection, 10) or []
    assert (document.version_no, document.reading) == (1, POOR)
    assert document.reading_job == published
    assert (await review.collections(world.owner()))[0].to_check == 1


async def test_a_document_that_was_never_stored_is_listed_with_its_reading(world: World) -> None:
    refused = await refuse(world, "bad scan", POOR)
    review = create_reading_review(world.api)
    (document,) = await review.documents(world.owner(), world.collection, 10) or []
    assert (document.title, document.in_force, document.reading) == (None, False, POOR)
    assert document.reading_job == refused


async def test_only_the_organisations_owners_admins_and_auditors_see_readings(world: World) -> None:
    await ingest(world, "tariff", JAN, POOR)
    review, user = create_reading_review(world.api), uuid.uuid4()
    for role in ("knowledge_owner", "platform_admin", "auditor"):
        seen = await review.documents(
            Caller(world.org_id, user, frozenset({role})), world.collection, 10
        )
        assert seen is not None, role
        assert seen[0].reading == POOR, role
    strangers = (
        Caller(world.org_id, user, frozenset({"employee"})),
        Caller(world.org_id, user, frozenset()),
        Caller(uuid.uuid4(), user, frozenset({"knowledge_owner"})),
    )
    for caller in strangers:
        assert await review.documents(caller, world.collection, 10) is None
        assert await review.collections(caller) == []


async def test_an_owner_accepts_a_reading_once_and_it_is_audited(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    review, owner = create_reading_review(world.api), world.owner()
    assert await review.accept(owner, job)
    assert await review.accept(owner, job)
    (document,) = await review.documents(owner, world.collection, 10) or []
    assert document.accepted_at is not None
    assert (await review.collections(owner))[0].to_check == 0
    assert world.audit(job) == [
        ("audit.reading_accepted", {"job_id": str(job), "actor_id": str(owner.user_id)})
    ]
    assert not await review.accept(owner, uuid.uuid4())


async def test_an_auditor_and_a_stranger_answer_nothing(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    review = create_reading_review(world.api)
    auditor = Caller(world.org_id, uuid.uuid4(), frozenset({"auditor"}))
    nobody = Caller(world.org_id, None, frozenset({"knowledge_owner"}))
    for caller in (auditor, nobody):
        with pytest.raises(PermissionError):
            await review.accept(caller, job)
        with pytest.raises(PermissionError):
            await review.reread(caller, job)
    other = Caller(uuid.uuid4(), uuid.uuid4(), frozenset({"knowledge_owner"}))
    assert not await review.accept(other, job)
    assert await review.reread(other, job) == ("not_found", None)
    assert world.audit(job) == []


async def test_a_reread_replaces_the_passages_and_keeps_the_version(world: World) -> None:
    job = await ingest(world, "tarjff", JAN, POOR)
    review, owner = create_reading_review(world.api), world.owner()
    outcome, new_job = await review.reread(owner, job)
    assert outcome == "queued"
    assert new_job is not None
    assert await review.reread(owner, job) == ("busy", None)  # one at a time
    (_, noted) = world.audit(job)[-1]
    assert world.audit(job)[-1][0] == "audit.document_reread"
    assert (noted["new_job_id"], noted["actor_id"]) == (str(new_job), str(owner.user_id))

    claimed = await create_ingestion_queue(world.worker, world.org_id).claim("w1")
    assert claimed is not None
    assert (claimed.id, claimed.doc_family_id, claimed.source_ext) == (new_job, "tariff", "pdf")
    (document,) = await review.documents(owner, world.collection, 10) or []
    assert document.in_force, "the old passages are searched while the file is read again"
    assert document.reading == POOR

    version = claimed.replaces_version
    assert version is not None
    await create_chunk_repository(world.worker).replace_chunks(
        world.org_id, version, [chunk("tariff")], sha256=sha("tariff"),
        complete=JobCompletion(new_job, "w1", 1), reread=True,
    )  # fmt: skip
    await create_reading_store(world.worker, world.org_id).save(new_job, GOOD)
    assert await world.search() == {"tariff"}
    assert await world.known("tariff")
    assert not await world.known("tarjff")
    (document,) = await review.documents(owner, world.collection, 10) or []
    assert (document.reading, document.reading_job, document.version_no) == (GOOD, new_job, 1)
    starts = world.scalar(
        "SELECT lower(valid) FROM knowledge.document_version WHERE id = :v", v=version
    )
    assert starts == JAN


async def same_text_again(world: World, key: str) -> uuid.UUID:
    """A job that found its text already stored: done, and it names no version."""
    job = await world.running_job(key)
    await create_ingestion_queue(world.worker, world.org_id).complete(
        job, "w1", chunk_count=1, document_id=await world.document(), version_id=None
    )
    return job


async def test_an_old_file_never_takes_the_place_of_a_newer_version(world: World) -> None:
    await ingest(world, "tariff 2025", JAN, POOR)
    old = await same_text_again(world, "tariff 2025 again")
    review = create_reading_review(world.api)
    assert (await review.reread(world.owner(), old))[0] == "queued", "nothing newer yet"
    claimed = await create_ingestion_queue(world.worker, world.org_id).claim("w1")
    assert claimed is not None
    assert claimed.replaces_version is not None
    queue = create_ingestion_queue(world.worker, world.org_id)
    assert await queue.quarantine(claimed.id, "w1", error_code="low_quality", detail="ocr_quality")
    await ingest(world, "tariff 2026", datetime(2026, 6, 1, tzinfo=UTC), GOOD)
    assert await review.reread(world.owner(), old) == ("version_ended", None)


async def test_an_old_file_does_not_replace_a_version_that_was_held_meanwhile(world: World) -> None:
    await ingest(world, "tariff 2025", JAN, POOR)
    held, _ = await world.hold("tariff 2026", "k-held")
    old = await same_text_again(world, "tariff 2025 again")
    await create_held_review(world.api).accept(world.owner(), held)
    assert await create_reading_review(world.api).reread(world.owner(), old) == (
        "version_ended",
        None,
    )


async def test_owners_asking_at_the_same_time_get_one_job(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    review = create_reading_review(world.api)
    answers = await asyncio.gather(*(review.reread(world.owner(), job) for _ in range(4)))
    assert sorted(outcome for outcome, _ in answers) == ["busy", "busy", "busy", "queued"]


async def test_another_text_still_needs_a_reread(world: World) -> None:
    version = await world.publish("tariff", JAN)
    done = JobCompletion(await world.running_job("k"), "w1", 1)
    with pytest.raises(VersionChangedError):
        await create_chunk_repository(world.worker).replace_chunks(
            world.org_id, version, [chunk("other")], sha256=sha("other"), complete=done
        )


async def test_a_reread_of_a_refused_file_is_an_ordinary_new_try(world: World) -> None:
    await ingest(world, "tariff", JAN, GOOD)
    refused = await refuse(world, "bad scan", POOR)
    outcome, new_job = await create_reading_review(world.api).reread(world.owner(), refused)
    assert outcome == "queued"
    assert new_job is not None
    job = await create_ingestion_queue(world.worker, world.org_id).get(new_job)
    assert job is not None
    assert job.replaces_version is None  # another file: it must never overwrite the one in force


async def test_a_reread_that_failed_can_be_tried_again_for_the_same_version(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    review, owner = create_reading_review(world.api), world.owner()
    _, first = await review.reread(owner, job)
    assert first is not None
    queue = create_ingestion_queue(world.worker, world.org_id)
    claimed = await queue.claim("w1")
    assert claimed is not None
    assert await queue.quarantine(first, "w1", error_code="low_quality", detail="digit_mismatch")
    outcome, second = await review.reread(owner, first)
    assert outcome == "queued"
    assert second is not None
    again = await queue.get(second)
    assert again is not None
    assert again.replaces_version == claimed.replaces_version is not None


async def test_a_version_that_ended_is_not_read_again(world: World) -> None:
    job = await ingest(world, "tariff 2025", JAN, POOR)
    await world.publish("tariff 2026", datetime(2026, 6, 1, tzinfo=UTC))
    outcome = await create_reading_review(world.api).reread(world.owner(), job)
    assert outcome == ("version_ended", None)


async def test_saving_again_replaces_the_reading_and_its_acceptance(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    review, owner = create_reading_review(world.api), world.owner()
    await review.accept(owner, job)
    await create_reading_store(world.worker, world.org_id).save(job, GOOD)
    (document,) = await review.documents(owner, world.collection, 10) or []
    assert (document.reading, document.accepted_at) == (GOOD, None)


@pytest.mark.parametrize(
    "concerns",
    [
        '[{"page": 1, "problem": "Ravi Kumar"}]',
        '[{"page": "1", "problem": "unsure"}]',
        '[{"page": 1, "problem": "unsure", "text": "x"}]',
        '[{"page": 0, "problem": "unsure"}]',
        '["unsure"]',
        "{}",
    ],
)
async def test_no_text_fits_in_a_stored_reading(world: World, concerns: str) -> None:
    job = await world.running_job("k")
    with pytest.raises(IntegrityError), world.root.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO knowledge.read_report (job_id, org_id, kind, parts, clean, tables, "
                "tables_clean, scripts, concerns) VALUES (:j, :o, 'typed', 1, 1, 0, 0, '{}', "
                "CAST(:c AS jsonb))"
            ),
            {"j": job, "o": world.org_id, "c": concerns},
        )


@pytest.mark.parametrize("bad", [{"clean": 5}, {"tables_clean": 3}, {"scripts": ("Ravi",)}])
async def test_a_reading_that_does_not_add_up_is_refused(
    world: World, bad: dict[str, object]
) -> None:
    job = await world.running_job("k")
    with pytest.raises(IntegrityError):
        await create_reading_store(world.worker, world.org_id).save(job, replace(GOOD, **bad))


async def test_the_api_cannot_write_a_reading(world: World) -> None:
    job = await ingest(world, "tariff", JAN, POOR)
    with pytest.raises(DBAPIError):
        await create_reading_store(world.api, world.org_id).save(job, GOOD)
