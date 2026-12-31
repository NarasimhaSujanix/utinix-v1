"""The Lens-to-Vault adapters, end to end on fakes: queue a file, run the worker, retrieve it."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest

from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.api.app import create_app
from utinix.api.lens_adapters import (
    IST,
    SCAN_WAIT_LIMIT,
    CortexDocumentEmbedder,
    Publications,
    ShieldMask,
    UnclaimedWrite,
    UnknownCollection,
    UnknownObject,
    VaultChunkStore,
    VaultJobStore,
    VaultObjects,
    build_api_deps,
    build_worker_deps,
    fit_breadcrumb,
    to_job,
)
from utinix.cortex.errors import (
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
)
from utinix.cortex.fakes import FakeEmbedder
from utinix.cortex.ports import Vector
from utinix.lens.api import (
    MAX_ATTEMPTS,
    SCAN_PENDING,
    ClaimLost,
    DocumentMeta,
    Embedding,
    FailureReason,
    IngestionError,
    IngestionJob,
    JobState,
    ObjectNotReady,
    Span,
    StoredChunk,
    StoredMatch,
    WorkerMustStop,
    document_family,
    pdfium_extractor,
    run_pending_job,
)
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.vault.fakes import (
    FakeChunkRepository,
    FakeIngestionQueue,
    FakeKnowledgeIntake,
    FakeObjectStore,
    FakeRetrieval,
)
from utinix.vault.ports import (
    MAX_BREADCRUMB_CHARS,
    MAX_BREADCRUMB_DEPTH,
    SCAN_TIMEOUT,
    ClaimLostError,
    CollectionRef,
    DatabaseConfigError,
    IngestionJobRow,
    JobCompletion,
    ManagedObjectStore,
    NewChunk,
    ObjectStore,
    RetrievalScope,
    ScannerStore,
    ScanPending,
)
from utinix_server import lens_worker

ORG = uuid.uuid4()
SAFETY = CollectionRef(uuid.uuid4(), "Safety", "ORG", frozenset({"field-staff"}))
DOC = b"# Pole rules\n\nRule 2. The lineman attaches two earthing sets. Call 9876543210.\n"


class _CountingQueue(FakeIngestionQueue):
    """Counts completions, whoever asks: the publish transaction or the job store."""

    completions = 0

    async def complete(
        self,
        job_id: uuid.UUID,
        worker: str,
        *,
        chunk_count: int,
        document_id: uuid.UUID | None,
        version_id: uuid.UUID | None,
    ) -> bool:
        self.completions += 1
        return await super().complete(
            job_id,
            worker,
            chunk_count=chunk_count,
            document_id=document_id,
            version_id=version_id,
        )


@dataclass
class _SpyChunks(FakeChunkRepository):
    """Records the `complete` each publish was given, so a test can see who finished the job."""

    completes: list[JobCompletion | None] = field(default_factory=lambda: [])

    async def publish_version(  # noqa: PLR0913 - mirrors the port
        self,
        org_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
        *,
        sha256: str | None = None,
        effective_to: datetime | None = None,
        complete: JobCompletion | None = None,
    ) -> uuid.UUID:
        self.completes.append(complete)
        return await super().publish_version(
            org_id,
            document_id,
            chunks,
            effective_from,
            sha256=sha256,
            effective_to=effective_to,
            complete=complete,
        )


class World:
    """Fakes for every Vault and Cortex port, wired as the worker wires the real ones."""

    def __init__(self, tmp: Path, embedder: object | None = None) -> None:
        self.retrieval = FakeRetrieval()
        self.queue = _CountingQueue()
        self.chunks = _SpyChunks(self.retrieval, queue=self.queue)
        self.intake = FakeKnowledgeIntake(self.chunks, ORG, collections={SAFETY.id: SAFETY})
        self.objects = FakeObjectStore()
        self.manifest = tmp / "sources.json"
        self.deps = build_worker_deps(
            org_id=ORG,
            worker="w1",
            queue=self.queue,
            intake=self.intake,
            chunks=self.chunks,
            objects=self.objects,
            embedder=embedder or FakeEmbedder(dim=1024),  # type: ignore[arg-type] - a port fake
            manifest=self.manifest,
        )

    async def submit(self, data: bytes = DOC, **job: object) -> IngestionJob:
        object_id = await self.objects.put(data, mime="text/markdown", privacy_class="ORG")
        if self.objects.status[object_id] == "pending":  # same bytes again: already judged
            await self.objects.record_verdict(
                object_id, "clean", move_to="ut-documents", engine="clamav:test"
            )
        self.intake.objects.add(object_id)
        fields: dict[str, object] = {
            "job_id": str(uuid.uuid4()),
            "collection_id": "Safety",
            "object_ref": str(object_id),
            "filename": "rules.md",
            "request_fingerprint": "a" * 64,
        } | job
        return await self.deps.jobs.create(
            IngestionJob(**fields),  # type: ignore[arg-type] - test fields, typed by the dataclass
            idempotency_key=f"key-{uuid.uuid4()}",
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


async def test_a_queued_file_becomes_retrievable_chunks_with_the_collections_audience(
    world: World,
) -> None:
    queued = await world.submit()
    done = await run_pending_job(world.deps)

    assert done is not None
    assert (done.job_id, done.state) == (queued.job_id, JobState.SUCCEEDED)
    row = world.queue.jobs[uuid.UUID(done.job_id)]
    assert (row.status, row.chunk_count) == ("done", done.chunk_count)
    assert row.document_version_id is not None
    stored = world.retrieval.chunks
    assert stored
    assert all(c.audience == SAFETY.audience for c in stored)
    assert not any("9876543210" in c.content for c in stored), "masked at ingress (I-6)"
    hits = await world.retrieval.retrieve(
        RetrievalScope(ORG, frozenset({"field-staff"})),
        "earthing sets",
        list(stored[0].embedding),
        datetime.now(UTC) + timedelta(seconds=1),
    )
    assert hits
    manifest = json.loads(world.manifest.read_text())
    assert manifest[str(row.document_version_id)]["title"] == "Pole rules"


async def test_the_worker_masks_with_shield_keeping_a_documents_names(world: World) -> None:
    await world.submit(
        b"# Earthing\n\nRule 3. Report faults to Smt Sunita Devi, Mob9876543210, "
        b"or Aadhaar 2341.2341.2346 holders at the office.\n"
    )
    await run_pending_job(world.deps)

    text = " ".join(c.content for c in world.retrieval.chunks)
    assert "Smt Sunita Devi" in text
    assert "XXXXXX3210" in text
    assert "9876543210" not in text
    assert "XXXX XXXX 2346" in text
    assert "2341.2341" not in text


async def test_the_collection_may_be_named_or_given_by_id_and_both_land_in_one_family(
    world: World,
) -> None:
    by_name = await world.submit()
    by_id = await world.submit(collection_id=str(SAFETY.id))
    rows = [world.queue.jobs[uuid.UUID(j.job_id)] for j in (by_name, by_id)]
    assert rows[0].doc_family_id == rows[1].doc_family_id
    assert rows[0].collection_id == SAFETY.id


async def test_the_filename_is_not_kept_only_its_extension(world: World) -> None:
    queued = await world.submit(filename="ramesh-aadhaar-1234.MD")
    row = world.queue.jobs[uuid.UUID(queued.job_id)]
    assert row.source_ext == "md"
    assert "ramesh" not in (row.doc_family_id or "")


async def test_unknown_collection_is_refused_before_anything_is_queued(world: World) -> None:
    with pytest.raises(UnknownCollection):
        await world.submit(collection_id="Nowhere")
    assert not world.queue.jobs


async def test_the_same_content_again_is_not_published_twice(world: World) -> None:
    await world.submit(doc_family_id="pole-rules")
    await run_pending_job(world.deps)
    await world.submit(doc_family_id="pole-rules")
    world.queue.not_before.clear()  # skip the backoff
    second = await run_pending_job(world.deps)
    assert second is not None
    assert second.state is JobState.SUCCEEDED
    assert len({c.document_version_id for c in world.retrieval.chunks}) == 1
    assert {c.status for c in world.retrieval.chunks} == {"effective"}, "nothing was replaced"


class DownEmbedder:
    async def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "document"]
    ) -> list[Vector]:
        raise ConnectionError("embedding server down")


async def test_a_dependency_outage_retries_then_quarantines_after_the_cap(
    tmp_path: Path,
) -> None:
    world = World(tmp_path, DownEmbedder())
    queued = await world.submit()
    job_id = uuid.UUID(queued.job_id)
    states: list[JobState] = []
    for _ in range(MAX_ATTEMPTS + 1):
        world.queue.not_before.clear()  # skip the backoff
        finished = await run_pending_job(world.deps)
        assert finished is not None
        states.append(finished.state)
    assert states == [JobState.FAILED] * MAX_ATTEMPTS + [JobState.QUARANTINED]
    row = world.queue.jobs[job_id]
    assert (row.status, row.error_code, row.failure_detail) == (
        "quarantined",
        FailureReason.DEPENDENCY_UNAVAILABLE.value,
        "embed_or_store",
    )
    assert [j.job_id for j in await world.deps.jobs.list_quarantined(limit=10)] == [str(job_id)]


async def test_a_bad_document_is_quarantined_at_once_with_a_typed_reason(world: World) -> None:
    # A type outside the allowlist is refused at the intake gate, before any parser, as
    # TYPE_NOT_ALLOWED: the extension alone decides it here. (A malformed PDF payload is
    # CORRUPT instead, because it is an allowed type a parser then fails on - see
    # `test_a_malformed_pdf_is_quarantined`.)
    await world.submit(data=b"\x00\x01\x02binary\x00", filename="x.odt")
    finished = await run_pending_job(world.deps)
    assert finished is not None
    assert finished.state is JobState.QUARANTINED
    assert finished.failure is not None
    assert finished.failure.reason is FailureReason.TYPE_NOT_ALLOWED
    assert finished.failure.retryable is False
    row = next(iter(world.queue.jobs.values()))
    assert row.failure_detail == "extension_not_allowed"


async def test_a_malformed_pdf_is_quarantined_as_corrupt(world: World) -> None:
    await world.submit(data=b"%PDF-1.7\x00\x01 not a real pdf", filename="x.pdf")
    finished = await run_pending_job(world.deps)
    assert finished is not None
    assert finished.state is JobState.QUARANTINED
    assert finished.failure is not None
    assert finished.failure.reason is FailureReason.CORRUPT


def _row(**fields: object) -> IngestionJobRow:
    base: dict[str, object] = {
        "id": uuid.uuid4(),
        "collection_id": SAFETY.id,
        "object_id": uuid.uuid4(),
        "status": "queued",
        "attempts": 0,
    } | fields
    return IngestionJobRow(**base)  # type: ignore[arg-type] - test fields, typed by the dataclass


@pytest.mark.parametrize(
    ("fields", "state"),
    [
        ({"status": "queued"}, JobState.PENDING),
        ({"status": "queued", "error_code": "dependency_unavailable"}, JobState.FAILED),
        ({"status": "running"}, JobState.RUNNING),
        ({"status": "done"}, JobState.SUCCEEDED),
        ({"status": "quarantined", "error_code": "corrupt"}, JobState.QUARANTINED),
        ({"status": "failed", "error_code": "worker_lost"}, JobState.QUARANTINED),
    ],
)
def test_queue_states_map_onto_lens_states(fields: dict[str, object], state: JobState) -> None:
    assert to_job(_row(**fields)).state is state


def test_the_reapers_worker_lost_reads_as_a_dependency_outage() -> None:
    failure = to_job(_row(status="failed", error_code="worker_lost")).failure
    assert failure is not None
    assert (failure.reason, failure.detail_code) == (
        FailureReason.DEPENDENCY_UNAVAILABLE,
        "worker_lost",
    )


async def test_an_unknown_job_id_is_none_not_an_error(world: World) -> None:
    jobs = VaultJobStore(world.queue, world.intake)
    assert await jobs.get("not-a-uuid") is None
    assert await jobs.get(str(uuid.uuid4())) is None


async def test_the_api_answers_422_for_an_unknown_collection_and_202_for_a_known_one(
    world: World,
) -> None:
    app = create_app(ingestion_deps=build_api_deps(world.queue, world.intake))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:

        async def post(body: dict[str, str], key: str) -> httpx.Response:
            return await client.post(
                "/admin/v1/ingestions", json=body, headers={"Idempotency-Key": key}
            )

        body = {"collection_id": "Nowhere", "object_ref": str(uuid.uuid4())}
        refused = await post(body, "k" * 16)
        assert refused.status_code == 422
        assert refused.json()["code"] == "unknown_reference"
        body["collection_id"] = "Safety"
        unknown_object = await post(body, "i" * 16)
        assert unknown_object.status_code == 422
        assert unknown_object.json()["code"] == "unknown_reference"
        world.intake.objects.add(uuid.UUID(body["object_ref"]))
        accepted = await post(body, "j" * 16)
        assert accepted.status_code == 202
        assert accepted.json()["state"] == "pending"
        again = await post(body, "j" * 16)
        assert again.json()["job_id"] == accepted.json()["job_id"]


async def test_the_api_process_refuses_to_ingest(world: World) -> None:
    deps = build_api_deps(world.queue, world.intake)
    with pytest.raises(RuntimeError, match="worker"):
        await deps.embedder.embed(["x"])


def test_effective_from_is_start_of_day_ist_not_utc(world: World) -> None:
    """#79: a bare ``effective_from`` date names 00:00 in Asia/Kolkata, not in UTC.

    A rule stamped "effective 1 April" takes force at 00:00 IST on 1 April. Before the fix,
    the store wrote 2026-04-01T00:00:00+00:00 — 05:30 IST on 1 April, 5½ hours late — so a
    query "as of 31 March 23:59 IST" that should miss the rule returned it.
    """
    store = VaultChunkStore(
        world.chunks,
        world.intake,
        ORG,
        publications=Publications(),
        worker="w1",
    )
    start = store._start(date(2026, 4, 1))  # pyright: ignore[reportPrivateUsage]
    assert start == datetime(2026, 4, 1, 0, 0, tzinfo=IST)
    offset = start.utcoffset()
    assert offset is not None
    assert offset == timedelta(hours=5, minutes=30)


async def test_a_refused_database_login_stops_the_worker_and_quarantines_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued = await world.submit()

    async def refused(object_id: uuid.UUID) -> bytes:
        raise DatabaseConfigError("authentication")

    monkeypatch.setattr(world.objects, "get", refused)
    with pytest.raises(WorkerMustStop, match="authentication"):
        await run_pending_job(world.deps)
    row = world.queue.jobs[uuid.UUID(queued.job_id)]
    assert row.status == "running", "left for the reaper, never judged a bad document (#442)"
    second = await world.submit()
    async with asyncio.timeout(5):  # the worker stops instead of backing off and retrying
        with pytest.raises(WorkerMustStop):
            await lens_worker.work(world.deps, world.queue, asyncio.Event())
    assert world.queue.jobs[uuid.UUID(second.job_id)].status == "running"


class RaisingEmbedder:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "document"]
    ) -> list[Vector]:
        raise self._error


class RaisingStore:
    """An object store whose `get` raises what Vault raises for each fault."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def get(self, object_id: uuid.UUID) -> bytes:
        raise self._error


def _objects(error: Exception) -> VaultObjects:
    return VaultObjects(RaisingStore(error))  # type: ignore[arg-type] - a one-method port stand-in


@pytest.mark.parametrize("error", [ModelUnavailable("x"), ModelTimeout("x"), ModelOverloaded("x")])
async def test_model_outage_is_connection_error(error: Exception) -> None:
    embedder = CortexDocumentEmbedder(RaisingEmbedder(error))
    with pytest.raises(ConnectionError) as caught:
        await embedder.embed(["secret policy text"])
    assert caught.value.__cause__ is error
    assert "secret" not in str(caught.value)


async def test_invalid_model_output_is_not_an_outage() -> None:
    error = InvalidModelOutput("bad shape")
    with pytest.raises(InvalidModelOutput) as caught:
        await CortexDocumentEmbedder(RaisingEmbedder(error)).embed(["a"])
    assert caught.value is error


@pytest.mark.parametrize(
    ("error", "reason", "code"),
    [
        (LookupError("gone"), FailureReason.CORRUPT, "object_missing"),
        (PermissionError("blocked"), FailureReason.MALWARE_FOUND, "object_blocked"),
        (ValueError("sha mismatch"), FailureReason.CORRUPT, "object_checksum"),
    ],
)
async def test_object_faults_are_typed(error: Exception, reason: FailureReason, code: str) -> None:
    with pytest.raises(IngestionError) as caught:
        await _objects(error).fetch(str(uuid.uuid4()))
    assert (caught.value.reason, caught.value.detail_code) == (reason, code)
    assert caught.value.__cause__ is error


async def test_blocked_object_quarantines_without_retry(world: World) -> None:
    queued = await world.submit()
    object_id = uuid.UUID(queued.object_ref)
    world.objects.status[object_id] = "blocked"
    finished = await run_pending_job(world.deps)
    assert finished is not None
    assert finished.state is JobState.QUARANTINED
    assert finished.attempts == 1
    assert finished.failure is not None
    assert finished.failure.retryable is False
    assert finished.failure.reason is FailureReason.MALWARE_FOUND
    assert finished.failure.detail_code == "object_blocked"


async def test_object_store_outage_still_retries() -> None:
    with pytest.raises(ConnectionError):
        await _objects(ConnectionError("store down")).fetch(str(uuid.uuid4()))


SAMPLES_93 = [
    "+91 98765 43210",
    "98765 43210",
    "98765-43210",
    "09876543210",
    "1234  5678  9012",
    "1234.5678.9012",
    "Aadhaar123456789012",
    "Mob9876543210",
    "phone_9876543210",
    "51-0000012345",
]

_SHIELD_MISSES = {"1234  5678  9012", "1234.5678.9012"}
_SHIELD_MISS = pytest.mark.xfail(
    strict=True, reason="Shield misses this format; reported to Shield owner"
)
_SHIELD_SAMPLES = [
    pytest.param(sample, marks=_SHIELD_MISS) if sample in _SHIELD_MISSES else sample
    for sample in SAMPLES_93
]


@pytest.mark.parametrize("sample", _SHIELD_SAMPLES)
async def test_shield_mask_covers_issue_93_formats(sample: str) -> None:
    masked, count = await ShieldMask().mask(f"call {sample} now")
    assert count >= 1
    assert not re.search(r"\d{5,}", masked)


class _BackdatedChunks(FakeChunkRepository):
    async def publish_version(self, *args: object, **kwargs: object) -> uuid.UUID:
        raise ValueError("effective_from must be after the current version starts")


async def test_backdated_version_is_typed(tmp_path: Path) -> None:
    world = World(tmp_path)
    pubs = Publications()
    pubs.claim(str(SAFETY.id), "fam", uuid.uuid4())
    store = VaultChunkStore(
        _BackdatedChunks(world.retrieval), world.intake, ORG, publications=pubs, worker="w1"
    )
    chunk = StoredChunk(
        ordinal=0,
        text="Rule 2.",
        breadcrumb=(),
        page=None,
        span=Span(0, 7),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )
    with pytest.raises(IngestionError) as caught:
        await store.write(
            collection_id=str(SAFETY.id),
            doc_family_id="fam",
            meta=DocumentMeta(title="t", media_type="text/plain"),
            chunks=[chunk],
            content_sha256="a" * 64,
        )
    assert caught.value.reason is FailureReason.CORRUPT
    assert caught.value.detail_code == "backdated_version"


async def test_an_empty_audience_is_not_mislabelled_as_backdated(tmp_path: Path) -> None:
    open_collection = CollectionRef(uuid.uuid4(), "Open", "ORG", frozenset())
    world = World(tmp_path)
    intake = FakeKnowledgeIntake(
        world.chunks, ORG, collections={open_collection.id: open_collection}
    )
    store = VaultChunkStore(
        _BackdatedChunks(world.retrieval), intake, ORG, publications=Publications(), worker="w1"
    )
    chunk = StoredChunk(
        ordinal=0,
        text="Rule 2.",
        breadcrumb=(),
        page=None,
        span=Span(0, 7),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )
    with pytest.raises(ValueError, match="audience") as caught:
        await store.write(
            collection_id=str(open_collection.id),
            doc_family_id="fam",
            meta=DocumentMeta(title="t", media_type="text/plain"),
            chunks=[chunk],
            content_sha256="a" * 64,
        )
    assert not isinstance(caught.value, IngestionError)


async def test_a_pdfs_chunk_boxes_reach_the_vault_bboxes_column(world: World) -> None:
    pdf = minimal_pdf(["The distribution company bills a contracted load charge.\nMeter reading."])
    await world.submit(data=pdf, filename="tariff.pdf")
    deps = replace(world.deps, registry=ExtractorRegistry((pdfium_extractor(),)))
    done = await run_pending_job(deps)

    assert done is not None
    assert done.state is JobState.SUCCEEDED, done
    stored = world.retrieval.chunks
    assert stored
    for chunk in stored:
        assert chunk.bboxes
        for page, x0, y0, x1, y1 in chunk.bboxes:
            assert page == 1
            assert 0 <= x0 < x1 <= 1
            assert 0 <= y0 < y1 <= 1


async def test_create_rejects_unknown_object(world: World) -> None:
    store = VaultJobStore(world.queue, world.intake)
    job = IngestionJob(
        job_id=str(uuid.uuid4()),
        collection_id="Safety",
        object_ref=str(uuid.uuid4()),
        filename="rules.md",
        request_fingerprint="a" * 64,
    )

    with pytest.raises(UnknownObject):
        await store.create(job, idempotency_key="k" * 16)

    assert not world.queue.jobs, "nothing is queued for an object that is not live"


async def test_update_says_whether_the_outcome_was_recorded(world: World) -> None:
    """A job reaped and claimed by another worker is not this one's to finish (review of #738)."""
    await world.submit()
    job = await world.deps.jobs.claim_pending()
    assert job is not None
    row_id, outcome = uuid.UUID(job.job_id), replace(job, state=JobState.SUCCEEDED)
    world.queue.locked_by[row_id] = "w2"

    assert await world.deps.jobs.update(outcome) is False
    assert world.queue.jobs[row_id].status == "running"
    world.queue.locked_by[row_id] = "w1"
    assert await world.deps.jobs.update(outcome) is True
    assert world.queue.jobs[row_id].status == "done"


class _FlakyQueue(FakeIngestionQueue):
    """A queue whose first heartbeat raises (a database blip), then answers `answer`."""

    def __init__(self, *, answer: bool = True) -> None:
        super().__init__()
        self.calls = 0
        self.answer = answer
        self.second_call = asyncio.Event()

    async def heartbeat(self, job_id: uuid.UUID, worker: str) -> bool:
        del job_id, worker
        self.calls += 1
        if self.calls == 1:
            raise ConnectionError("blip")
        self.second_call.set()
        return self.answer


async def _claimed(
    monkeypatch: pytest.MonkeyPatch, queue: _FlakyQueue
) -> tuple[VaultJobStore, IngestionJob]:
    """Queue one job and claim it, which starts its heartbeat task."""
    monkeypatch.setattr("utinix.api.lens_adapters.random.uniform", _no_jitter)
    intake = FakeKnowledgeIntake(
        FakeChunkRepository(FakeRetrieval()), ORG, collections={SAFETY.id: SAFETY}
    )
    object_id = uuid.uuid4()
    intake.objects.add(object_id)  # create() refuses an object that is not live (#93)
    store = VaultJobStore(queue, intake, worker="w1", heartbeat_seconds=0.001)
    await store.create(
        IngestionJob(
            job_id=str(uuid.uuid4()),
            collection_id="Safety",
            object_ref=str(object_id),
            filename="rules.md",
            request_fingerprint="a" * 64,
        ),
        idempotency_key="k",
    )
    job = await store.claim_pending()
    assert job is not None
    return store, job


def _no_jitter(low: float, high: float) -> float:
    del low, high
    return 0.0


async def test_heartbeat_survives_one_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review Focus 2: one failed heartbeat must not end heartbeating for the whole job."""
    queue = _FlakyQueue()
    store, job = await _claimed(monkeypatch, queue)
    async with asyncio.timeout(5):
        await queue.second_call.wait()
    assert queue.calls >= 2
    assert await store.still_held(job) is True
    assert not store._beats[job.job_id].done()  # pyright: ignore[reportPrivateUsage] - beat must still run
    await store.update(replace(job, state=JobState.SUCCEEDED))  # stops the beat task


async def test_still_held_false_after_claim_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    queue = _FlakyQueue(answer=False)
    store, job = await _claimed(monkeypatch, queue)
    async with asyncio.timeout(5):
        await queue.second_call.wait()
    assert await store.still_held(job) is False
    await store.update(replace(job, state=JobState.SUCCEEDED))


async def test_lost_flag_short_circuits_and_a_reclaim_starts_clean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queue = _FlakyQueue(answer=True)
    store, job = await _claimed(monkeypatch, queue)
    async with asyncio.timeout(5):
        await queue.second_call.wait()
    store._lost.add(job.job_id)  # pyright: ignore[reportPrivateUsage] - queue says held, flag says lost
    calls = queue.calls
    assert await store.still_held(job) is False
    assert queue.calls == calls  # answered from the flag, no heartbeat
    assert job.job_id not in store._beats  # pyright: ignore[reportPrivateUsage] - stale beat stopped
    # The same job is claimed again (another worker failed it back to the queue).
    queue.jobs[uuid.UUID(job.job_id)] = replace(queue.jobs[uuid.UUID(job.job_id)], status="queued")
    again = await store.claim_pending()
    assert again is not None
    assert await store.still_held(again) is True
    await store.update(replace(again, state=JobState.SUCCEEDED))


async def test_update_forgets_a_recorded_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    queue = _FlakyQueue(answer=False)
    store, job = await _claimed(monkeypatch, queue)
    async with asyncio.timeout(5):
        await store._beats[job.job_id]  # pyright: ignore[reportPrivateUsage] - beat ends on a loss
    assert job.job_id in store._lost  # pyright: ignore[reportPrivateUsage] - the loss is recorded
    await store.update(replace(job, state=JobState.SUCCEEDED))
    assert job.job_id not in store._lost  # pyright: ignore[reportPrivateUsage] - ended job leaves no loss


async def _claimed_store(world: World, family: str = "fam") -> VaultChunkStore:
    """A chunk store whose worker "w1" holds a queued job for `family`, as a real run has.

    Since #88 a write publishes and completes the claimed job in one step, so a direct write
    needs a claim (an unclaimed one raises `UnclaimedWrite`).
    """
    await world.submit(doc_family_id=family)
    row = await world.queue.claim("w1")
    assert row is not None
    publications = Publications()
    publications.claim(str(SAFETY.id), family, row.id)
    return VaultChunkStore(world.chunks, world.intake, ORG, publications=publications, worker="w1")


async def test_chunk_store_passes_page_and_breadcrumb(tmp_path: Path) -> None:
    world = World(tmp_path)
    store = await _claimed_store(world)
    chunk = StoredChunk(
        ordinal=0,
        text="Rule 2.",
        breadcrumb=("Policy", "3 Leave"),
        page=4,
        span=Span(0, 7),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )
    await store.write(
        collection_id=str(SAFETY.id),
        doc_family_id="fam",
        meta=DocumentMeta(title="t", media_type="text/plain"),
        chunks=[chunk],
        content_sha256="a" * 64,
    )
    (stored,) = world.retrieval.chunks
    assert (stored.page_start, stored.page_end) == (4, 4)
    assert stored.breadcrumb == ("Policy", "3 Leave")


@pytest.mark.parametrize(
    ("heading", "stored_name", "title"),
    [
        ("", "00NIT-KIOSK 100 KVA [PHONE].pdf", "00NIT-KIOSK 100 KVA [PHONE]"),
        ("Tariff order 2026", "scan.pdf", "Tariff order 2026"),  # its own heading wins
        ("", None, "Untitled document"),  # no name stored: as before
    ],
)
async def test_a_document_without_a_heading_is_named_after_its_masked_file(
    tmp_path: Path, heading: str, stored_name: str | None, title: str
) -> None:
    """Spark A, 31 Dec: every scanned PDF showed as "Untitled document" in chat and the console."""
    world = World(tmp_path)
    await world.submit(doc_family_id="fam")
    row = await world.queue.claim("w1")
    assert row is not None
    if stored_name is not None:
        world.intake.names[row.object_id] = stored_name
    publications = Publications()
    publications.claim(str(SAFETY.id), "fam", row.id, row.object_id)
    store = VaultChunkStore(world.chunks, world.intake, ORG, publications=publications, worker="w1")
    chunk = StoredChunk(
        ordinal=0,
        text="Rule 2.",
        breadcrumb=("Policy",),
        page=1,
        span=Span(0, 7),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )
    await store.write(
        collection_id=str(SAFETY.id),
        doc_family_id="fam",
        meta=DocumentMeta(title=heading, media_type="application/pdf"),
        chunks=[chunk],
        content_sha256="b" * 64,
    )
    assert list(world.intake.titles.values()) == [title]


def _fits_vault(breadcrumb: tuple[str, ...]) -> bool:
    return (
        len(breadcrumb) <= MAX_BREADCRUMB_DEPTH
        and sum(len(segment) for segment in breadcrumb) <= MAX_BREADCRUMB_CHARS
        and not any("\x00" in segment for segment in breadcrumb)
    )


def test_a_breadcrumb_within_vaults_limits_is_unchanged() -> None:
    assert fit_breadcrumb(("Policy", "3 Leave", "3.2 Casual leave")) == (
        "Policy",
        "3 Leave",
        "3.2 Casual leave",
    )


def test_a_614_character_heading_is_clipped_not_refused() -> None:
    heading = "Explanation " + "x" * 602
    fitted = fit_breadcrumb(("Tariff Order", heading))
    assert _fits_vault(fitted)
    assert fitted[0] == "Tariff Order"
    assert fitted[1].startswith("Explanation ")
    assert fitted[1].endswith("\u2026")


def test_a_20_level_breadcrumb_keeps_the_root_and_the_deepest_levels() -> None:
    levels = tuple(f"Level {depth}" for depth in range(1, 21))
    fitted = fit_breadcrumb(levels)
    assert _fits_vault(fitted)
    assert len(fitted) == MAX_BREADCRUMB_DEPTH
    assert fitted[0] == "Level 1"
    assert fitted[1:] == levels[-(MAX_BREADCRUMB_DEPTH - 1) :]


def test_a_deep_breadcrumb_of_long_headings_fits_the_total() -> None:
    levels = tuple(f"{depth} " + "y" * 200 for depth in range(1, 21))
    fitted = fit_breadcrumb(levels)
    assert _fits_vault(fitted)
    assert fitted[0].startswith("1 ")
    assert fitted[-1].startswith("20 ")


def test_nul_is_removed_from_breadcrumb_segments() -> None:
    assert fit_breadcrumb(("Pol\x00icy", "\x00", "3 Leave")) == ("Policy", "3 Leave")


async def test_an_oversized_breadcrumb_is_stored_not_quarantined(tmp_path: Path) -> None:
    world = World(tmp_path)
    store = await _claimed_store(world)
    heading = "Explanation " + "x" * 602
    deep = tuple(f"Level {depth}" for depth in range(1, 21))
    chunks = [
        StoredChunk(
            ordinal=ordinal,
            text="Rule 2.",
            breadcrumb=breadcrumb,
            page=None,
            span=Span(0, 7),
            embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
        )
        for ordinal, breadcrumb in enumerate((("Order", heading), deep))
    ]
    await store.write(
        collection_id=str(SAFETY.id),
        doc_family_id="fam",
        meta=DocumentMeta(title="t", media_type="text/plain"),
        chunks=chunks,
        content_sha256="a" * 64,
    )
    stored = [chunk.breadcrumb for chunk in world.retrieval.chunks]
    assert len(stored) == 2
    assert all(_fits_vault(breadcrumb) for breadcrumb in stored)


async def test_already_expired_document_is_typed(tmp_path: Path) -> None:
    world = World(tmp_path)
    store = VaultChunkStore(
        world.chunks, world.intake, ORG, publications=Publications(), worker="w1"
    )
    chunk = StoredChunk(
        ordinal=0,
        text="Rule 2.",
        breadcrumb=(),
        page=None,
        span=Span(0, 7),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )
    meta = DocumentMeta(
        title="t",
        media_type="text/plain",
        effective_from=date(2026, 4, 1),
        effective_to=date(2026, 3, 31),
    )
    with pytest.raises(IngestionError) as caught:
        await store.write(
            collection_id=str(SAFETY.id),
            doc_family_id="fam",
            meta=meta,
            chunks=[chunk],
            content_sha256="a" * 64,
        )
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.CORRUPT,
        "expired_before_start",
    )


def test_effective_to_is_the_start_of_the_next_day_in_ist(world: World) -> None:
    store = VaultChunkStore(
        world.chunks, world.intake, ORG, publications=Publications(), worker="w1"
    )
    end = store._end(date(2026, 3, 31))  # pyright: ignore[reportPrivateUsage]
    assert end == datetime(2026, 4, 1, 0, 0, tzinfo=IST)
    assert store._end(None) is None  # pyright: ignore[reportPrivateUsage]


_ONE = StoredChunk(
    ordinal=0,
    text="Rule 2.",
    breadcrumb=(),
    page=None,
    span=Span(0, 7),
    embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
)


async def test_effective_to_reaches_vault_through_the_store(tmp_path: Path) -> None:
    """The store passes the end to Vault: gone at 00:00 IST the day after `effective_to`."""
    world = World(tmp_path)
    store = await _claimed_store(world)
    await store.write(
        collection_id=str(SAFETY.id),
        doc_family_id="fam",
        meta=DocumentMeta(
            title="t",
            media_type="text/plain",
            effective_from=date(2026, 1, 1),
            effective_to=date(2026, 3, 31),
        ),
        chunks=[_ONE],
        content_sha256="a" * 64,
    )
    scope = RetrievalScope(ORG, SAFETY.audience)
    dense = [0.1] * 1024

    async def found(as_of: datetime) -> int:
        return len(await world.retrieval.retrieve(scope, "rule", dense, as_of))

    assert await found(datetime(2026, 3, 31, 23, 59, tzinfo=IST)) == 1
    assert await found(datetime(2026, 4, 1, 0, 0, tzinfo=IST)) == 0


async def test_a_one_day_window_is_accepted(tmp_path: Path) -> None:
    world = World(tmp_path)
    store = await _claimed_store(world)
    day = date(2026, 4, 1)
    await store.write(
        collection_id=str(SAFETY.id),
        doc_family_id="fam",
        meta=DocumentMeta(title="t", media_type="text/plain", effective_from=day, effective_to=day),
        chunks=[_ONE],
        content_sha256="a" * 64,
    )


async def test_update_does_not_complete_twice(world: World) -> None:
    """The publish finishes the job inside `publish_version`; `update` adds no completion."""
    await world.submit(doc_family_id="pole-rules")
    done = await run_pending_job(world.deps)
    assert done is not None
    assert done.state is JobState.SUCCEEDED
    job_id = uuid.UUID(done.job_id)
    assert world.chunks.completes == [JobCompletion(job_id, "w1", done.chunk_count)]
    assert world.queue.completions - len(world.chunks.completes) == 0  # none from update
    row = world.queue.jobs[job_id]
    published = {c.document_version_id for c in world.retrieval.chunks}
    assert (row.status, row.document_version_id) == ("done", next(iter(published)))
    assert row.document_id is not None


async def test_dedup_success_still_completes(world: World) -> None:
    await world.submit(doc_family_id="pole-rules")
    await run_pending_job(world.deps)
    await world.submit(doc_family_id="pole-rules")
    world.queue.not_before.clear()  # skip the backoff
    second = await run_pending_job(world.deps)  # same content: nothing is written
    assert second is not None
    assert second.state is JobState.SUCCEEDED
    assert len(world.chunks.completes) == 1  # only the first job published
    assert world.queue.completions == 2  # the second was finished by `update`
    assert world.queue.jobs[uuid.UUID(second.job_id)].status == "done"


class _LostChunks(FakeChunkRepository):
    async def publish_version(self, *args: object, **kwargs: object) -> uuid.UUID:
        raise ClaimLostError("reaped")


async def test_chunk_store_maps_claim_lost(tmp_path: Path) -> None:
    world = World(tmp_path)
    pubs = Publications()
    pubs.claim(str(SAFETY.id), "fam", uuid.uuid4())
    store = VaultChunkStore(
        _LostChunks(world.retrieval), world.intake, ORG, publications=pubs, worker="w1"
    )
    chunk = StoredChunk(
        ordinal=0,
        text="Rule 2.",
        breadcrumb=(),
        page=None,
        span=Span(0, 7),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )
    with pytest.raises(ClaimLost):
        await store.write(
            collection_id=str(SAFETY.id),
            doc_family_id="fam",
            meta=DocumentMeta(title="t", media_type="text/plain"),
            chunks=[chunk],
            content_sha256="a" * 64,
        )


async def test_a_lost_beat_removes_its_own_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    queue = _FlakyQueue(answer=False)
    store, job = await _claimed(monkeypatch, queue)
    task = store._beats[job.job_id]  # pyright: ignore[reportPrivateUsage] - the beat under test
    async with asyncio.timeout(5):
        await task
    assert job.job_id not in store._beats  # pyright: ignore[reportPrivateUsage] - removed itself


async def test_write_without_a_claim_fails_loudly_and_publishes_nothing(tmp_path: Path) -> None:
    world = World(tmp_path)
    store = VaultChunkStore(
        world.chunks, world.intake, ORG, publications=Publications(), worker="w1"
    )
    with pytest.raises(UnclaimedWrite):
        await store.write(
            collection_id=str(SAFETY.id),
            doc_family_id="fam",
            meta=DocumentMeta(title="t", media_type="text/plain"),
            chunks=[_stored_chunk()],
            content_sha256="a" * 64,
        )
    assert world.chunks.completes == []
    assert world.retrieval.chunks == []


def _stored_chunk() -> StoredChunk:
    return StoredChunk(
        ordinal=0,
        text="Rule 2.",
        breadcrumb=(),
        page=None,
        span=Span(0, 7),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )


async def test_a_completed_publish_ends_the_beat_without_a_loss(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    queue = _FlakyQueue(answer=False)  # the finished job no longer answers a heartbeat
    store, job = await _claimed(monkeypatch, queue)
    beat = store._beats[job.job_id]  # pyright: ignore[reportPrivateUsage] - the task to await
    store._publications.record(  # pyright: ignore[reportPrivateUsage] - the publish just committed
        job.collection_id, document_family(job), uuid.uuid4(), uuid.uuid4(), completed=True
    )
    caplog.set_level("WARNING")
    async with asyncio.timeout(5):
        await beat
    assert job.job_id not in store._lost  # pyright: ignore[reportPrivateUsage] - no loss recorded
    assert "lens.job.claim_lost" not in caplog.text
    assert await store.still_held(job) is True


async def test_a_lost_claim_leaves_no_publication_claim_behind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queue = _FlakyQueue(answer=False)
    store, job = await _claimed(monkeypatch, queue)
    async with asyncio.timeout(5):
        await queue.second_call.wait()
    key = (job.collection_id, document_family(job))
    assert store._publications.claimed(*key) is not None  # pyright: ignore[reportPrivateUsage] - held until the loss is seen
    assert await store.still_held(job) is False
    assert store._publications.claimed(*key) is None  # pyright: ignore[reportPrivateUsage] - released


async def test_a_pending_scan_is_a_wait_not_corrupt() -> None:
    with pytest.raises(ObjectNotReady) as caught:
        await _objects(ScanPending("scan not finished")).fetch(str(uuid.uuid4()))
    assert isinstance(caught.value.__cause__, ScanPending)


async def test_a_pending_object_waits_without_using_up_attempts(world: World) -> None:
    queued = await world.submit()
    object_id = uuid.UUID(queued.object_ref)
    job_id = uuid.UUID(queued.job_id)
    world.objects.status[object_id] = "pending"
    for _ in range(MAX_ATTEMPTS * 3):  # far more waits than the attempt cap allows failures
        finished = await run_pending_job(world.deps)
        assert finished is not None
        assert finished.state is JobState.FAILED
        assert finished.failure is not None
        assert finished.failure.detail_code == SCAN_PENDING
        assert world.queue.jobs[job_id].status == "queued"
        assert world.queue.jobs[job_id].attempts == 0  # the claim was handed back
        assert await run_pending_job(world.deps) is None  # not before the recheck delay
        world.queue.not_before.clear()
    await world.objects.record_verdict(
        object_id, "clean", move_to="ut-documents", engine="clamav:test"
    )
    done = await run_pending_job(world.deps)
    assert done is not None
    assert done.state is JobState.SUCCEEDED
    assert done.chunk_count > 0


async def test_a_document_is_read_seconds_after_its_scan_not_half_a_minute(world: World) -> None:
    # The console asks for the ingestion right after the upload, so the first look nearly always
    # comes before the scan, which takes about a second. Someone is watching the screen.
    now = datetime(2026, 12, 22, tzinfo=UTC)
    world.queue.clock = lambda: now
    queued = await world.submit()
    object_id = uuid.UUID(queued.object_ref)
    world.objects.status[object_id] = "pending"
    await run_pending_job(world.deps)
    await world.objects.record_verdict(
        object_id, "clean", move_to="ut-documents", engine="clamav:test"
    )
    now += timedelta(seconds=5)
    done = await run_pending_job(world.deps)
    assert done is not None
    assert done.state is JobState.SUCCEEDED


async def test_a_scan_that_never_finishes_ends_as_a_typed_timeout(world: World) -> None:
    now = datetime(2026, 12, 22, tzinfo=UTC)
    world.queue.clock = lambda: now
    queued = await world.submit()
    job_id = uuid.UUID(queued.job_id)
    world.objects.status[uuid.UUID(queued.object_ref)] = "pending"
    assert (await run_pending_job(world.deps)) is not None  # inside the limit: a wait
    assert world.queue.jobs[job_id].failure_detail == SCAN_PENDING
    states: list[JobState] = []
    for _ in range(MAX_ATTEMPTS + 1):
        now += SCAN_WAIT_LIMIT + timedelta(seconds=1)  # past the limit: counted as failures
        world.queue.not_before.clear()
        finished = await run_pending_job(world.deps)
        assert finished is not None
        states.append(finished.state)
    row = world.queue.jobs[job_id]
    assert row.failure_detail == SCAN_TIMEOUT
    assert row.status in {"failed", "quarantined"}  # it ends; it never loops forever
    assert JobState.FAILED in states


async def test_lens_facing_stores_cannot_reach_unscanned_bytes() -> None:
    for protocol in (ObjectStore, ManagedObjectStore):
        assert not hasattr(protocol, "get_for_scan")  # only `ScannerStore` has it
    assert hasattr(ScannerStore, "get_for_scan")
    assert not hasattr(VaultObjects, "get_for_scan")


# ------------------------------------------------------------------- the same text again

RULE = b"Rule 2. The lineman attaches two earthing sets before any work on the line."
APRIL, YEAR_END = date(2026, 4, 1), date(2099, 3, 31)
OLD = "(old cut) "


async def _ingest(world: World, data: bytes, **dates: object) -> IngestionJob:
    await world.submit(data, filename="rules.txt", doc_family_id="rules", **dates)
    done = await run_pending_job(world.deps)
    assert done is not None
    return done


def _cut_as_before(world: World) -> None:
    """The stored passages as an older pipeline left them: here, with a mark in front."""
    world.retrieval.chunks = [replace(c, content=OLD + c.content) for c in world.retrieval.chunks]


def _in_force(world: World) -> list[tuple[uuid.UUID, datetime, datetime | None, str, bool]]:
    return [
        (
            c.document_version_id,
            c.valid_from,
            c.valid_to,
            c.content.removeprefix(OLD),
            c.content.startswith(OLD),
        )
        for c in world.retrieval.chunks
        if c.status == "effective"
    ]


async def test_a_dated_document_gets_new_passages_and_keeps_its_version_and_period(
    world: World,
) -> None:
    await _ingest(world, RULE, effective_from=APRIL, effective_to=YEAR_END)
    _cut_as_before(world)
    ((version, start, end, content, _),) = _in_force(world)
    again = await _ingest(world, RULE, effective_from=APRIL, effective_to=YEAR_END)
    assert again.state is JobState.SUCCEEDED
    assert _in_force(world) == [(version, start, end, content, False)]
    row = world.queue.jobs[uuid.UUID(again.job_id)]
    assert (row.status, row.document_version_id) == ("done", version)
    assert str(version) in json.loads(world.manifest.read_text())


async def test_a_document_is_refreshed_while_a_later_version_waits(world: World) -> None:
    await _ingest(world, RULE, effective_from=APRIL)
    await _ingest(world, b"Rule 2. Three earthing sets.", effective_from=date(2098, 1, 1))
    _cut_as_before(world)
    for _ in range(2):  # a refresh, then nothing to do: never a back-dated refusal
        assert (await _ingest(world, RULE, effective_from=APRIL)).state is JobState.SUCCEEDED
        assert [old for *_, old in _in_force(world)] == [True, False]


async def test_other_text_for_the_same_date_never_replaces_what_is_in_force(world: World) -> None:
    await _ingest(world, RULE, effective_from=APRIL)
    before = _in_force(world)
    worse = await _ingest(world, RULE.replace(b"earthing", b"e@rthing"), effective_from=APRIL)
    assert worse.failure is not None
    assert worse.failure.detail_code == "backdated_version"
    assert _in_force(world) == before


@pytest.mark.parametrize(
    "richer",
    [
        {"page_start": 3, "page_end": 3},
        {"bboxes": ((3, 0.1, 0.1, 0.9, 0.2),)},
        {"breadcrumb": ("Rules", "Earthing")},
    ],
    ids=["pages", "boxes", "headings"],
)
async def test_a_poorer_copy_of_the_same_text_replaces_nothing(
    world: World, richer: dict[str, Any]
) -> None:
    await _ingest(world, RULE)
    _cut_as_before(world)
    world.retrieval.chunks = [replace(c, **richer) for c in world.retrieval.chunks]
    before = list(world.retrieval.chunks)
    titles = dict(world.intake.titles)
    assert (await _ingest(world, RULE)).state is JobState.SUCCEEDED
    assert world.retrieval.chunks == before
    assert world.intake.titles == titles


async def test_a_version_that_ended_meanwhile_is_not_refreshed_and_the_job_retries(
    tmp_path: Path,
) -> None:
    class _PublishesMeanwhile(FakeEmbedder):
        async def embed(
            self, texts: Sequence[str], *, kind: Literal["query", "document"]
        ) -> list[Vector]:
            vectors = await super().embed(texts, kind=kind)
            if world.retrieval.chunks:  # the second run: another worker is faster
                document = world.intake.families[SAFETY.id, "rules"]
                other = NewChunk("Rule 9.", vectors[0], SAFETY.audience)
                june = datetime(2026, 6, 1, tzinfo=UTC)
                await world.chunks.publish_version(ORG, document, [other], june)
            return vectors

    world = World(tmp_path, _PublishesMeanwhile(dim=1024))
    await _ingest(world, RULE, effective_from=APRIL)
    _cut_as_before(world)
    again = await _ingest(world, RULE)
    assert again.failure is not None
    assert (again.state, again.failure.retryable) == (JobState.FAILED, True)
    assert [content for _, _, _, content, _ in _in_force(world)] == [RULE.decode(), "Rule 9."]


async def test_a_refresh_follows_the_collections_audience_and_needs_the_claim(
    world: World,
) -> None:
    store = await _claimed_store(world)
    document = await world.intake.family_document(SAFETY.id, "fam", "t")
    old = NewChunk("Rule 2.", [0.1] * 1024, frozenset({"everyone"}))
    await world.chunks.publish_version(ORG, document, [old], datetime.now(UTC), sha256="a" * 64)
    one = {"collection_id": str(SAFETY.id), "doc_family_id": "fam", "content_sha256": "a" * 64}
    match = await store.compare(**one, chunks=[_ONE])
    assert match is StoredMatch.OUTDATED, "the same text, for other readers"
    (job_id,) = world.queue.jobs
    await world.queue.quarantine(job_id, "w1", error_code="corrupt", detail=None)
    with pytest.raises(ClaimLost):
        await store.refresh(**one, meta=DocumentMeta("t", "text/plain"), chunks=[_ONE])
    assert [c.audience for c in world.retrieval.chunks] == [old.audience]
