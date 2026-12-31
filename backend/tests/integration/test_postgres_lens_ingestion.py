"""Migration 0013 and Vault's Lens adapters on real Postgres, as the API and the worker logins.

The API queues (as a knowledge owner), the worker claims and finishes; row-level security keeps
one organisation's jobs, objects and documents from another's.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.api.lens_adapters import IST, Publications, VaultChunkStore, build_worker_deps
from utinix.cortex.fakes import FakeEmbedder
from utinix.lens.api import DocumentMeta, Embedding, JobState, Span, StoredChunk, run_pending_job
from utinix.vault.api import (
    create_chunk_repository,
    create_ingestion_queue,
    create_knowledge_intake,
    create_object_store,
    create_retrieval,
)
from utinix.vault.internal.objects import LocalObjectStore
from utinix.vault.ports import NewChunk, NewIngestionJob, RetrievalScope

pytestmark = pytest.mark.integration

OWNER = ("knowledge_owner",)
DENSE = [1.0] + [0.0] * 1023


@pytest.fixture
def org(migrated_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    """A fresh organisation with one collection readable by field staff."""
    org_id, collection = uuid.uuid4(), uuid.uuid4()
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                "default_audience) VALUES (:c, :o, 'Safety', 'ORG', '{field-staff}')"
            ),
            {"c": collection, "o": org_id},
        )
    return org_id, collection


def _scanner(engine: AsyncEngine, org_id: uuid.UUID, root: Path) -> LocalObjectStore:
    return LocalObjectStore(engine, org_id, root, roles=("scanner",))


async def clean(
    worker_engine: AsyncEngine, org_id: uuid.UUID, tmp_path: Path, object_id: uuid.UUID
) -> None:
    """The scan job's verdict: ingestion waits for it (#93)."""
    scanner = LocalObjectStore(worker_engine, org_id, tmp_path, roles=("scanner",))
    await scanner.record_verdict(
        object_id, "clean", move_to="ut-documents", engine="clamav:1.4/27512"
    )


def new_job(collection: uuid.UUID, object_id: uuid.UUID, key: str) -> NewIngestionJob:
    return NewIngestionJob(
        collection_id=collection,
        object_id=object_id,
        idempotency_key=key,
        request_fingerprint=hashlib.sha256(key.encode()).hexdigest(),
        doc_family_id="pole-rules",
        source_ext="md",
        max_attempts=4,
    )


async def test_queue_claim_complete_and_replay(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, collection = org
    objects = create_object_store(api_engine, org_id, tmp_path)
    object_id = await objects.put(b"# Rules\n", mime="text/markdown", privacy_class="ORG")
    api_queue = create_ingestion_queue(api_engine, org_id, OWNER)

    first = await api_queue.create(new_job(collection, object_id, "key-1"))
    replay = await api_queue.create(new_job(collection, object_id, "key-1"))
    assert (first.status, replay.id) == ("queued", first.id)
    assert first.document_id is None
    assert first.collection_id == collection

    worker = create_ingestion_queue(worker_engine, org_id)
    claimed = await worker.claim("w1")
    assert claimed is not None
    assert (claimed.id, claimed.attempts) == (first.id, 1)
    assert await worker.heartbeat(first.id, "w1")
    assert not await worker.complete(
        first.id, "w2", chunk_count=1, document_id=None, version_id=None
    ), "only the claiming worker may finish a job"

    intake = create_knowledge_intake(worker_engine, org_id)
    document = await intake.family_document(collection, "pole-rules", "Rules")
    assert await intake.family_document(collection, "pole-rules", "Rules v2") == document
    sha = hashlib.sha256(b"masked text").hexdigest()
    version = await create_chunk_repository(worker_engine).publish_version(
        org_id,
        document,
        [NewChunk("Rules", DENSE, frozenset({"field-staff"}))],
        datetime.now(UTC) - timedelta(seconds=1),
        sha256=sha,
    )
    assert await intake.version_with_content(collection, "pole-rules", sha) is not None
    assert await intake.version_with_content(collection, "other-family", sha) is None
    assert await intake.version_with_content(collection, "pole-rules", None) is not None
    assert await intake.version_with_content(collection, "other-family", None) is None
    assert await worker.complete(
        first.id, "w1", chunk_count=1, document_id=document, version_id=version
    )
    done = await api_queue.get(first.id)
    assert done is not None
    assert (done.status, done.document_id, done.document_version_id) == (
        "done",
        document,
        version,
    )
    assert await _scanner(api_engine, org_id, tmp_path).get_for_scan(object_id) == b"# Rules\n"


async def test_retryable_failures_then_quarantine(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    migrated_engine: Engine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, collection = org
    object_id = await create_object_store(api_engine, org_id, tmp_path).put(
        b"x", mime="text/plain", privacy_class="ORG"
    )
    api_queue = create_ingestion_queue(api_engine, org_id, OWNER)
    job = await api_queue.create(new_job(collection, object_id, "key-2"))
    worker = create_ingestion_queue(worker_engine, org_id)

    assert await worker.claim("w1") is not None
    status = await worker.fail(job.id, "w1", error_code="dependency_unavailable", detail="embed")
    assert status == "queued"
    with migrated_engine.begin() as conn:  # skip the backoff
        conn.execute(
            text("UPDATE knowledge.ingestion_job SET run_after = now() WHERE id = :j"),
            {"j": job.id},
        )
    assert await worker.claim("w1") is not None
    assert await worker.quarantine(job.id, "w1", error_code="corrupt", detail="bad_zip")
    held = await api_queue.quarantined(10)
    assert [(j.id, j.status, j.failure_detail, j.failure_retryable) for j in held] == [
        (job.id, "quarantined", "bad_zip", False)
    ]


async def test_defer_waits_without_an_attempt_and_times_out_as_scan_timeout(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    migrated_engine: Engine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, collection = org
    object_id = await create_object_store(api_engine, org_id, tmp_path).put(
        b"scanning", mime="text/plain", privacy_class="ORG"
    )
    job = await create_ingestion_queue(api_engine, org_id, OWNER).create(
        new_job(collection, object_id, "key-defer")
    )
    worker = create_ingestion_queue(worker_engine, org_id)
    wait = {"delay": timedelta(seconds=30), "wait_limit": timedelta(minutes=30)}
    code = "dependency_unavailable"

    claimed = await worker.claim("w1")
    assert claimed is not None
    assert claimed.attempts == 1
    assert await worker.defer(job.id, "w1", error_code=code, detail="scan_pending", **wait)
    waiting = await worker.get(job.id)
    assert waiting is not None
    assert (waiting.status, waiting.attempts, waiting.failure_detail) == (
        "queued",
        0,
        "scan_pending",
    )
    assert await worker.claim("w1") is None  # the delay has not passed
    assert await worker.defer(job.id, "w2", error_code=code, detail="x", **wait) is None  # not ours

    with migrated_engine.begin() as conn:  # the job is old, and the delay is over
        conn.execute(
            text(
                "UPDATE knowledge.ingestion_job SET run_after = now(), "
                "created_at = now() - interval '1 hour' WHERE id = :j"
            ),
            {"j": job.id},
        )
    assert await worker.claim("w1") is not None
    assert await worker.defer(job.id, "w1", error_code=code, detail="scan_pending", **wait) == (
        "queued"  # attempts 1 of max: the failure path counted it and retries
    )
    late = await worker.get(job.id)
    assert late is not None
    assert (late.attempts, late.failure_detail) == (1, "scan_timeout")


async def test_another_organisation_sees_nothing(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, collection = org
    object_id = await create_object_store(api_engine, org_id, tmp_path).put(
        b"secret", mime="text/plain", privacy_class="ORG"
    )
    job = await create_ingestion_queue(api_engine, org_id, OWNER).create(
        new_job(collection, object_id, "key-3")
    )
    stranger = uuid.uuid4()
    assert await create_ingestion_queue(api_engine, stranger, OWNER).get(job.id) is None
    assert await create_ingestion_queue(worker_engine, stranger).claim("w9") is None
    assert await create_knowledge_intake(worker_engine, stranger).collection("Safety") is None
    with pytest.raises(LookupError):
        await create_object_store(api_engine, stranger, tmp_path).get(object_id)


async def test_ordinary_staff_cannot_queue(
    api_engine: AsyncEngine, org: tuple[uuid.UUID, uuid.UUID], tmp_path: Path
) -> None:
    org_id, collection = org
    object_id = await create_object_store(api_engine, org_id, tmp_path).put(
        b"y", mime="text/plain", privacy_class="ORG"
    )
    staff = create_ingestion_queue(api_engine, org_id, ())
    with pytest.raises(Exception, match="row-level security"):
        await staff.create(new_job(collection, object_id, "key-4"))


async def test_tampered_bytes_are_refused(
    api_engine: AsyncEngine, org: tuple[uuid.UUID, uuid.UUID], tmp_path: Path
) -> None:
    org_id, _ = org
    store = create_object_store(api_engine, org_id, tmp_path)
    object_id = await store.put(b"original", mime="text/plain", privacy_class="ORG")
    assert await store.put(b"original", mime="text/plain", privacy_class="ORG") == object_id
    digest = hashlib.sha256(b"original").hexdigest()
    (tmp_path / f"sha256/{digest[:2]}/{digest[2:4]}/{digest}").write_bytes(b"altered!")  # same size
    with pytest.raises(ValueError, match="sha256"):
        await _scanner(api_engine, org_id, tmp_path).get_for_scan(object_id)


async def test_object_exists_for_live_object(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, _ = org
    objects = create_object_store(api_engine, org_id, tmp_path)
    object_id = await objects.put(b"# Rules\n", mime="text/markdown", privacy_class="ORG")
    intake = create_knowledge_intake(worker_engine, org_id)

    assert await intake.object_exists(object_id)
    assert not await intake.object_exists(uuid.uuid4())


async def test_deleted_object_is_not_live(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    migrated_engine: Engine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, _ = org
    objects = create_object_store(api_engine, org_id, tmp_path)
    object_id = await objects.put(b"# Gone\n", mime="text/markdown", privacy_class="ORG")
    with migrated_engine.begin() as conn:
        updated = conn.execute(
            text("UPDATE storage.stored_object SET deleted_at = now() WHERE id = :i"),
            {"i": object_id},
        )
        assert updated.rowcount == 1

    assert not await create_knowledge_intake(worker_engine, org_id).object_exists(object_id)


async def test_blocked_object_is_not_live(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    migrated_engine: Engine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, _ = org
    objects = create_object_store(api_engine, org_id, tmp_path)
    object_id = await objects.put(b"# Bad\n", mime="text/markdown", privacy_class="ORG")
    with migrated_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.user_roles', 'scanner', true)"))
        updated = conn.execute(
            text(
                "UPDATE storage.stored_object SET scan_status = 'blocked', scanned_at = now(), "
                "scan_engine = 'clamav:1.4/27512', scan_reason = 'encrypted' WHERE id = :i"
            ),
            {"i": object_id},
        )
        assert updated.rowcount == 1

    assert not await create_knowledge_intake(worker_engine, org_id).object_exists(object_id)


async def test_foreign_org_object_is_not_live(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_a, _ = org
    object_id = await create_object_store(api_engine, org_a, tmp_path).put(
        b"# Mine\n", mime="text/markdown", privacy_class="ORG"
    )

    assert await create_knowledge_intake(worker_engine, org_a).object_exists(object_id)
    assert not await create_knowledge_intake(worker_engine, uuid.uuid4()).object_exists(object_id)


AS_OF = datetime(2100, 1, 1, tzinfo=UTC)  # after any effective_from the job takes
MARKDOWN = b"# Policy\n\n## 3 Leave\n\nAn officer may take casual leave of twelve days a year.\n"


async def _ingest_markdown(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org_id: uuid.UUID,
    collection: uuid.UUID,
    tmp_path: Path,
) -> None:
    objects = create_object_store(api_engine, org_id, tmp_path)
    object_id = await objects.put(MARKDOWN, mime="text/markdown", privacy_class="ORG")
    await clean(worker_engine, org_id, tmp_path, object_id)
    await create_ingestion_queue(api_engine, org_id, OWNER).create(
        new_job(collection, object_id, f"key-{object_id}")
    )
    deps = build_worker_deps(
        org_id=org_id,
        worker="w1",
        queue=create_ingestion_queue(worker_engine, org_id),
        intake=create_knowledge_intake(worker_engine, org_id),
        chunks=create_chunk_repository(worker_engine),
        objects=create_object_store(worker_engine, org_id, tmp_path),
        embedder=FakeEmbedder(dim=1024),
    )
    job = await run_pending_job(deps)
    assert job is not None
    assert job.state is JobState.SUCCEEDED


async def test_ingested_text_document_has_breadcrumbs_end_to_end(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    org_id, collection = org
    await _ingest_markdown(api_engine, worker_engine, org_id, collection, tmp_path)
    scope = RetrievalScope(org_id, frozenset({"field-staff"}))
    hits = await create_retrieval(api_engine).retrieve(scope, "casual leave", DENSE, AS_OF)
    assert hits
    body = [h for h in hits if "casual leave" in h.content]
    assert body
    assert {h.breadcrumb for h in body} == {("Policy", "3 Leave")}
    assert all((h.page_start, h.page_end) == (None, None) for h in hits), "no pages in Markdown"


@pytest.mark.leak
async def test_document_for_one_audience_is_invisible_to_another_group(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    """#132 leak probe: page and breadcrumb ride the same filter as the content."""
    org_id, collection = org
    await _ingest_markdown(api_engine, worker_engine, org_id, collection, tmp_path)
    port, later = create_retrieval(api_engine), AS_OF
    staff = await port.retrieve(
        RetrievalScope(org_id, frozenset({"field-staff"})), "casual leave", DENSE, later
    )
    other = await port.retrieve(
        RetrievalScope(org_id, frozenset({"vigilance"})), "casual leave", DENSE, later
    )
    other_org = await port.retrieve(
        RetrievalScope(uuid.uuid4(), frozenset({"field-staff"})), "casual leave", DENSE, later
    )
    assert staff
    assert (other, other_org) == ([], [])


async def test_expired_version_is_not_current_for_dedup_but_in_force_bounded_one_is(
    worker_engine: AsyncEngine, org: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org_id, collection = org
    intake = create_knowledge_intake(worker_engine, org_id)
    repo = create_chunk_repository(worker_engine)
    now = datetime.now(UTC)
    new = [NewChunk("Rules", DENSE, frozenset({"field-staff"}))]
    live_sha, dead_sha = hashlib.sha256(b"live").hexdigest(), hashlib.sha256(b"dead").hexdigest()
    live = await intake.family_document(collection, "live", "Live")
    await repo.publish_version(
        org_id, live, new, now - timedelta(days=2), sha256=live_sha,
        effective_to=now + timedelta(days=2),
    )  # fmt: skip
    dead = await intake.family_document(collection, "dead", "Dead")
    await repo.publish_version(
        org_id, dead, new, now - timedelta(days=2), sha256=dead_sha,
        effective_to=now - timedelta(days=1),
    )  # fmt: skip
    assert await intake.version_with_content(collection, "live", live_sha) is not None
    assert await intake.version_with_content(collection, "dead", dead_sha) is None
    assert await intake.version_with_content(collection, "dead", None) is None, "it has ended"


async def test_effective_to_is_inclusive_in_ist(
    api_engine: AsyncEngine,
    worker_engine: AsyncEngine,
    org: tuple[uuid.UUID, uuid.UUID],
    tmp_path: Path,
) -> None:
    """The adapter, not a hand-made bound, carries the last day in force to Vault (#132)."""
    org_id, collection = org
    # The write publishes and completes a claimed job in one transaction (#88), so claim one.
    object_id = await create_object_store(api_engine, org_id, tmp_path).put(
        b"Rule 2.", mime="text/plain", privacy_class="ORG"
    )
    await create_ingestion_queue(api_engine, org_id, OWNER).create(
        new_job(collection, object_id, f"key-{object_id}")
    )
    claimed = await create_ingestion_queue(worker_engine, org_id).claim("w1")
    assert claimed is not None
    publications = Publications()
    publications.claim(str(collection), "fam", claimed.id)
    store = VaultChunkStore(
        create_chunk_repository(worker_engine),
        create_knowledge_intake(worker_engine, org_id),
        org_id,
        publications=publications,
        worker="w1",
    )
    await store.write(
        collection_id=str(collection),
        doc_family_id="fam",
        meta=DocumentMeta(
            title="t",
            media_type="text/plain",
            effective_from=date(2026, 1, 1),
            effective_to=date(2026, 3, 31),
        ),
        chunks=[
            StoredChunk(
                ordinal=0,
                text="Rule 2.",
                breadcrumb=(),
                page=None,
                span=Span(0, 7),
                embedding=Embedding(dense=tuple(DENSE), sparse={}),
            )
        ],
        content_sha256="b" * 64,
    )
    retrieval, scope = (
        create_retrieval(api_engine),
        RetrievalScope(org_id, frozenset({"field-staff"})),
    )

    async def found(as_of: datetime) -> int:
        return len(await retrieval.retrieve(scope, "rule", DENSE, as_of))

    assert await found(datetime(2026, 3, 31, 23, 59, tzinfo=IST)) == 1
    assert await found(datetime(2026, 4, 1, 0, 0, tzinfo=IST)) == 0
