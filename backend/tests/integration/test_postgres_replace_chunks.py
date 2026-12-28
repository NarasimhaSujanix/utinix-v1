"""`replace_chunks` on real Postgres: a re-upload refreshes the version in force (KN-06)."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from tests.integration import test_postgres_held_ingestion as held_tests
from tests.integration.test_postgres_held_ingestion import AS_OF, DENSE, World, chunk, sha
from utinix.vault.api import (
    create_chunk_repository,
    create_held_review,
    create_ingestion_queue,
    create_knowledge_intake,
    create_retrieval,
)
from utinix.vault.ports import (
    ClaimLostError,
    JobCompletion,
    NewChunk,
    RetrievalScope,
    VersionChangedError,
)

pytestmark = pytest.mark.integration
world = held_tests.world  # the same fixture: one organisation, collection and family

JAN, JUN = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 6, 1, tzinfo=UTC)
LATER = datetime(2098, 1, 1, tzinfo=UTC)


async def refresh(world: World, version: uuid.UUID, text: str, chunks: list[NewChunk]) -> None:
    """Replace the chunks of the version that was published from `text`, for a new job."""
    done = JobCompletion(await world.running_job(chunks[0].content), "w1", len(chunks))
    repo = create_chunk_repository(world.worker)
    await repo.replace_chunks(world.org_id, version, chunks, sha256=sha(text), complete=done)


async def search(world: World, as_of: datetime) -> set[str]:
    scope = RetrievalScope(world.org_id, frozenset({"field-staff"}))
    hits = await create_retrieval(world.api).retrieve(scope, "tariff", DENSE, as_of)
    return {hit.content for hit in hits}


def rows(world: World) -> list[tuple[object, ...]]:
    """Every chunk with its clause and version, in the order written."""
    with world.root.connect() as conn:
        found = conn.execute(
            text("SELECT c.content, c.ordinal, c.status, k.status, v.id, v.version_no, "
                 "v.sha256, c.valid = v.valid AND k.valid = v.valid "
                 "FROM knowledge.chunk c JOIN knowledge.clause k ON k.id = c.clause_id "
                 "JOIN knowledge.document_version v ON v.id = c.document_version_id "
                 "WHERE c.org_id = :o ORDER BY v.version_no, c.ordinal"),
            {"o": world.org_id},
        )  # fmt: skip
        return [tuple(row) for row in found]


async def test_replace_swaps_the_chunks_and_keeps_the_version(world: World) -> None:
    version = await world.publish("tariff v1", JAN)
    await refresh(world, version, "tariff v1", [chunk("tariff again")])
    await world.publish("tariff v2", LATER)  # filed now, in force later
    intake = create_knowledge_intake(world.worker, world.org_id)
    found = await intake.version_with_content(world.collection, "tariff", sha("tariff v1"))
    assert found == version, "in force until the later version starts"
    await refresh(world, version, "tariff v1", [chunk("tariff better")])
    assert await search(world, JUN) == await search(world, JAN) == {"tariff better"}
    assert await search(world, LATER) == {"tariff v2"}
    same = (version, 1, sha("tariff v1"))
    assert rows(world)[:3] == [
        ("tariff v1", 0, "superseded", "superseded", *same, False),  # replaced before v2 set an end
        ("tariff again", 1, "superseded", "superseded", *same, True),
        ("tariff better", 2, "effective", "effective", *same, True),
    ]


async def test_stored_chunks_equal_what_was_written(world: World) -> None:
    boxes = ((3, 0.1, 1 / 3, 0.30000000000000004, 1.0), (4, 0.0, 1e-07, 0.7, 0.9999999999999999))
    full = NewChunk(
        "नियम 4.2\n| a | b |", DENSE, frozenset({"field-staff", "HR-CO"}),
        page_start=3, page_end=4, breadcrumb=("Policy", 'अध्याय, "2"'), bboxes=boxes,
    )  # fmt: skip
    chunks = [full, replace(full, content="plain", page_start=None, page_end=None, bboxes=())]
    chunks += [NewChunk(f"rule {i}", DENSE, frozenset({"HR-CO"})) for i in range(10)]
    version = await world.publish("tariff v1", JAN)
    intake = create_knowledge_intake(world.worker, world.org_id)
    for written in (chunks, chunks[::-1]):
        await refresh(world, version, "tariff v1", written)
        assert await intake.stored_chunks(version) == [replace(c, embedding=()) for c in written]
    stranger = create_knowledge_intake(world.worker, uuid.uuid4())
    assert await stranger.stored_chunks(version) == []
    assert await stranger.version_with_content(world.collection, "tariff", sha("tariff v1")) is None


async def test_refusals_write_nothing(world: World) -> None:
    old = await world.publish("tariff v1", JAN)
    current = await world.publish("tariff v2", JUN)
    job = JobCompletion(await world.running_job("again"), "w1", 1)
    repo, before, new = create_chunk_repository(world.worker), rows(world), [chunk("tariff v3")]
    v1, v2 = sha("tariff v1"), sha("tariff v2")
    for org, version, held, chunks, complete, error in (
        (world.org_id, old, v1, new, job, VersionChangedError),  # ended when v2 started
        (world.org_id, current, v1, new, job, VersionChangedError),  # holds another text now
        (uuid.uuid4(), current, v2, new, job, VersionChangedError),
        (world.org_id, current, v2, new, replace(job, worker="w2"), ClaimLostError),
        (world.org_id, current, v2, [], job, ValueError),
    ):
        with pytest.raises(error):
            await repo.replace_chunks(org, version, chunks, sha256=held, complete=complete)
    assert rows(world) == before
    running = await create_ingestion_queue(world.worker, world.org_id).get(job.job_id)
    assert running is not None
    assert running.status == "running"


async def test_a_held_draft_is_still_acceptable_after_a_replace(world: World) -> None:
    version = await world.publish("tariff v1", JAN)
    held, _ = await world.hold("tariff draft", "scan")
    await refresh(world, version, "tariff v1", [chunk("tariff better")])
    assert await create_held_review(world.api).accept(world.owner(), held) == "accepted"
    assert await search(world, AS_OF) == {"tariff draft"}
    assert await search(world, JUN) == {"tariff better"}
