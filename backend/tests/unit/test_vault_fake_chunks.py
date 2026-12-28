"""Publishing contract on the fake (ADR 0006 point 6). The Postgres adapter runs the same cases."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from utinix.vault.fakes import FakeChunkRepository, FakeIngestionQueue, FakeRetrieval
from utinix.vault.ports import (
    ClaimLostError,
    JobCompletion,
    NewChunk,
    NewIngestionJob,
    RetrievalScope,
    VersionChangedError,
    validate_new_chunks,
    validate_window,
)

ORG, DOC = uuid.uuid4(), uuid.uuid4()
JAN, JUL, NOW = (datetime(2026, m, 1, tzinfo=UTC) for m in (1, 7, 12))
HR = RetrievalScope(ORG, frozenset({"HR-CO"}))


def chunk(content: str, audience: frozenset[str] = frozenset({"HR-CO"})) -> NewChunk:
    return NewChunk(content=content, embedding=(1.0, 0.0), audience=audience, clause_key="4.2")


async def seen(store: FakeRetrieval, as_of: datetime) -> set[str]:
    return {r.content for r in await store.retrieve(HR, "leave", (1.0, 0.0), as_of)}


async def test_new_version_supersedes_the_old_one_at_its_start() -> None:
    store = FakeRetrieval()
    repo = FakeChunkRepository(store, documents={DOC: ORG})
    await repo.publish_version(ORG, DOC, [chunk("leave v1")], JAN)
    await repo.publish_version(ORG, DOC, [chunk("leave v2")], JUL)
    assert await seen(store, NOW) == {"leave v2"}
    assert await seen(store, datetime(2026, 3, 1, tzinfo=UTC)) == {"leave v1"}


async def test_backdated_or_same_start_version_is_rejected() -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    await repo.publish_version(ORG, DOC, [chunk("leave v1")], JUL)
    with pytest.raises(ValueError, match="after the current version"):
        await repo.publish_version(ORG, DOC, [chunk("leave v0")], JAN)


async def test_other_orgs_document_is_not_found() -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    with pytest.raises(LookupError):
        await repo.publish_version(uuid.uuid4(), DOC, [chunk("x")], JAN)


BAD_AUDIENCES: list[frozenset[str]] = [frozenset(), frozenset({""}), frozenset({"HR-CO,VIG"})]


@pytest.mark.parametrize("audience", BAD_AUDIENCES)
async def test_bad_audience_is_rejected(audience: frozenset[str]) -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    with pytest.raises(ValueError, match="audience"):
        await repo.publish_version(ORG, DOC, [chunk("x", audience)], JAN)


async def test_empty_version_and_naive_time_are_rejected() -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    with pytest.raises(ValueError, match="at least one chunk"):
        await repo.publish_version(ORG, DOC, [], JAN)
    with pytest.raises(ValueError, match="timezone-aware"):
        await repo.publish_version(ORG, DOC, [chunk("x")], datetime(2026, 1, 1))  # noqa: DTZ001


async def test_fake_retrieval_returns_page_and_breadcrumb() -> None:
    store = FakeRetrieval()
    repo = FakeChunkRepository(store, documents={DOC: ORG})
    await repo.publish_version(
        ORG,
        DOC,
        [
            NewChunk(
                content="leave v1",
                embedding=(1.0, 0.0),
                audience=frozenset({"HR-CO"}),
                page_start=3,
                page_end=3,
                breadcrumb=("Policy", "3 Leave"),
            ),
            chunk("leave plain"),
        ],
        JAN,
    )
    hits = {r.content: r for r in await store.retrieve(HR, "leave", (1.0, 0.0), NOW)}
    first, plain = hits["leave v1"], hits["leave plain"]
    assert (first.page_start, first.page_end, first.breadcrumb) == (3, 3, ("Policy", "3 Leave"))
    assert (plain.page_start, plain.page_end, plain.breadcrumb) == (None, None, ())


@pytest.mark.parametrize("page", [0, -1])
def test_new_chunk_rejects_page_below_one(page: int) -> None:
    bad = NewChunk(content="x", embedding=(1.0,), audience=frozenset({"HR-CO"}), page_start=page)
    with pytest.raises(ValueError, match="page"):
        validate_new_chunks([bad], JAN)


def test_new_chunk_rejects_page_end_before_start() -> None:
    bad = NewChunk(
        content="x", embedding=(1.0,), audience=frozenset({"HR-CO"}), page_start=3, page_end=2
    )
    with pytest.raises(ValueError, match="page_end"):
        validate_new_chunks([bad], JAN)


@pytest.mark.parametrize(
    "breadcrumb", [("a",) * 17, ("x" * 501,), ("a" * 300, "b" * 201)], ids=["deep", "long", "sum"]
)
def test_new_chunk_rejects_oversized_breadcrumb(breadcrumb: tuple[str, ...]) -> None:
    bad = NewChunk(
        content="x", embedding=(1.0,), audience=frozenset({"HR-CO"}), breadcrumb=breadcrumb
    )
    with pytest.raises(ValueError, match="breadcrumb"):
        validate_new_chunks([bad], JAN)


def test_new_chunk_rejects_nul_in_breadcrumb() -> None:
    bad = NewChunk(
        content="x", embedding=(1.0,), audience=frozenset({"HR-CO"}), breadcrumb=("a\x00b",)
    )
    with pytest.raises(ValueError, match="breadcrumb"):
        validate_new_chunks([bad], JAN)


def test_window_end_must_follow_start() -> None:
    validate_window(JAN, None)
    validate_window(JAN, JUL)
    for bad in (
        JAN,
        datetime(2025, 1, 1, tzinfo=UTC),
        datetime.fromisoformat("2026-08-01T00:00:00"),
    ):
        with pytest.raises(ValueError, match=r"effective_to|timezone|aware"):
            validate_window(JAN, bad)


async def test_fake_publish_respects_effective_to() -> None:
    store = FakeRetrieval()
    repo = FakeChunkRepository(store, documents={DOC: ORG}, clock=lambda: NOW)
    await repo.publish_version(ORG, DOC, [chunk("leave v1")], JAN, effective_to=JUL)
    assert await seen(store, datetime(2026, 6, 30, tzinfo=UTC)) == {"leave v1"}
    assert await seen(store, JUL) == set()
    assert repo.current_version(DOC) is None  # NOW is after its end, so it is not current
    await repo.publish_version(ORG, DOC, [chunk("leave v2")], datetime(2026, 3, 1, tzinfo=UTC))
    assert await seen(store, datetime(2026, 2, 1, tzinfo=UTC)) == {"leave v1"}
    assert await seen(store, datetime(2026, 4, 1, tzinfo=UTC)) == {"leave v2"}


async def test_backdated_publish_against_a_bounded_current_version_is_rejected() -> None:
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG})
    await repo.publish_version(
        ORG, DOC, [chunk("v1")], datetime(2026, 3, 1, tzinfo=UTC), effective_to=JUL
    )
    with pytest.raises(ValueError, match="after the current version"):
        await repo.publish_version(ORG, DOC, [chunk("v0")], JAN)


async def _claimed_job(queue: FakeIngestionQueue, worker: str) -> uuid.UUID:
    await queue.create(
        NewIngestionJob(
            collection_id=uuid.uuid4(),
            object_id=uuid.uuid4(),
            idempotency_key="k",
            request_fingerprint="f" * 64,
            doc_family_id="fam",
            max_attempts=4,
        )
    )
    claimed = await queue.claim(worker)
    assert claimed is not None
    return claimed.id


async def test_fake_publish_with_complete_finishes_the_job_with_the_version() -> None:
    queue = FakeIngestionQueue()
    repo = FakeChunkRepository(FakeRetrieval(), documents={DOC: ORG}, queue=queue)
    job = await _claimed_job(queue, "w1")
    version = await repo.publish_version(
        ORG, DOC, [chunk("a"), chunk("b")], JAN, complete=JobCompletion(job, "w1", 2)
    )
    row = queue.jobs[job]
    assert (row.status, row.document_id, row.document_version_id, row.chunk_count) == (
        "done",
        DOC,
        version,
        2,
    )


async def test_fake_publish_with_lost_claim_keeps_no_version() -> None:
    queue = FakeIngestionQueue()
    store = FakeRetrieval()
    repo = FakeChunkRepository(store, documents={DOC: ORG}, queue=queue)
    job = await _claimed_job(queue, "w1")
    with pytest.raises(ClaimLostError):
        await repo.publish_version(
            ORG, DOC, [chunk("a")], JAN, complete=JobCompletion(job, "w2", 1)
        )
    assert store.chunks == []
    assert repo.current_version(DOC) is None
    assert queue.jobs[job].status == "running"


async def test_boxes_are_recorded_by_the_fake_and_default_to_empty() -> None:
    store = FakeRetrieval()
    repo = FakeChunkRepository(store, documents={DOC: ORG})
    boxed = NewChunk(
        content="boxed",
        embedding=(1.0, 0.0),
        audience=frozenset({"HR-CO"}),
        bboxes=((1, 0.1, 0.2, 0.9, 0.3),),
    )
    await repo.publish_version(ORG, DOC, [boxed, chunk("plain")], JAN)
    by_content = {c.content: c.bboxes for c in store.chunks}
    assert by_content == {"boxed": ((1, 0.1, 0.2, 0.9, 0.3),), "plain": ()}


@pytest.mark.parametrize(
    "box", [(0, 0.1, 0.1, 0.2, 0.2), (1, 0.1, 0.1, 1.2, 0.2), (1, 0.5, 0.1, 0.2, 0.2)]
)
def test_bad_boxes_are_rejected(box: tuple[float, float, float, float, float]) -> None:
    bad = NewChunk(content="x", embedding=(1.0,), audience=frozenset({"A"}), bboxes=(box,))
    with pytest.raises(ValueError, match="box"):
        validate_new_chunks([bad], JAN)


async def test_fake_replace_follows_the_sql_rules() -> None:
    sha, other = "a" * 64, "b" * 64
    now, store, queue = NOW, FakeRetrieval(), FakeIngestionQueue()
    repo = FakeChunkRepository(store, documents={DOC: ORG}, queue=queue, clock=lambda: now)
    version = await repo.publish_version(ORG, DOC, [chunk("leave v1")], JAN, sha256=sha)
    await queue.create(NewIngestionJob(uuid.uuid4(), uuid.uuid4(), "key", "f" * 64, "fam"))
    claimed = await queue.claim("w1")
    assert claimed is not None
    job, new, before = JobCompletion(claimed.id, "w1", 1), [chunk("leave better")], store.chunks
    for org, text, done, error in (
        (ORG, other, job, VersionChangedError),
        (uuid.uuid4(), sha, job, VersionChangedError),
        (ORG, sha, replace(job, worker="w2"), ClaimLostError),
    ):
        with pytest.raises(error):
            await repo.replace_chunks(org, version, new, sha256=text, complete=done)
    assert store.chunks == before
    later = datetime(2027, 1, 1, tzinfo=UTC)
    await repo.publish_version(ORG, DOC, [chunk("leave v2")], later, sha256=other)
    assert repo.version_with_content(DOC, sha) == version, "still in force until v2 starts"
    await repo.replace_chunks(ORG, version, new, sha256=sha, complete=job)
    assert await seen(store, NOW) == await seen(store, JAN) == {"leave better"}
    assert await seen(store, later) == {"leave v2"}
    now = later
    assert repo.version_with_content(DOC, sha) is None
