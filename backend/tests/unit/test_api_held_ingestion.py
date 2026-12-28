"""Held ingestions on fakes: the worker holds, an owner accepts or rejects (ADR 0032).

The Lens worker runs with Vault's fakes behind the real adapters, so a table whose numbers two
readers disagree on travels the whole way: held in Vault, out of search, then decided through
the admin routes by the caller the session names.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from utinix.api.app import create_app
from utinix.api.ingestion import HELD_PATH, QUARANTINE_PATH
from utinix.api.lens_adapters import (
    IST,
    LoggedAudit,
    Publications,
    VaultHeldStore,
    build_worker_deps,
    held_finding,
    to_job,
)
from utinix.cortex.fakes import FakeEmbedder
from utinix.keystone import Principal
from utinix.lens.api import (
    AuditEntry,
    Block,
    BlockKind,
    ClaimLost,
    DocumentMeta,
    Embedding,
    ExtractorRegistry,
    FailureReason,
    FailureRecord,
    HeldTable,
    IngestionDeps,
    IngestionError,
    IngestionJob,
    JobState,
    OcrDeps,
    OcrRegion,
    PageFacts,
    PageRoute,
    ParsedDocument,
    Span,
    StoredChunk,
    run_pending_job,
)
from utinix.lens.fakes import FakeOcr, FakePageRenderer
from utinix.vault.fakes import (
    FakeChunkRepository,
    FakeHeldReview,
    FakeIngestionQueue,
    FakeKnowledgeIntake,
    FakeObjectStore,
    FakeRetrieval,
)
from utinix.vault.ports import (
    MAX_HELD_FINDINGS,
    Caller,
    ClaimLostError,
    CollectionRef,
    HeldFinding,
    IngestionJobRow,
    JobHold,
    NewChunk,
    RetrievalScope,
    ReviewOutcome,
)
from utinix_server import main as server_main
from utinix_server.main import held_review_from_env

ORG = uuid.uuid4()
OWNER, SECOND_OWNER = uuid.uuid4(), uuid.uuid4()
TARIFFS = CollectionRef(uuid.uuid4(), "Tariffs", "ORG", frozenset({"field-staff"}))
PDF = b"%PDF-1.7 placeholder"
TEXT = "The licensee shall publish the tariff schedule on its website every year. " * 4
TABLE = (
    "<table><tr><td>Slab</td><td>Rate</td><td>Fixed</td></tr>"
    "<tr><td>0-50</td><td>1.95</td><td>40</td></tr>"
    "<tr><td>51-100</td><td>3.70</td><td>60</td></tr>"
    "<tr><td>101-200</td><td>4.80</td><td>85</td></tr></table>"
)
"""A tariff table as the vision model read it: 3.70 where the page says 3.10."""
TABLE_LINES = (
    OcrRegion("line", "Slab Rate Fixed", (120, 320, 880, 350), 0.98),
    OcrRegion("line", "0-50 1.95 40", (120, 360, 880, 390), 0.98),
    OcrRegion("line", "51-100 3.10 60", (120, 400, 880, 430), 0.98),
    OcrRegion("line", "101-200 4.80 85", (120, 440, 880, 470), 0.98),
)


class ScannedTariff:
    """A PDF parser stub: two pages of text, and a scanned page 3 that OCR must read."""

    media_types = frozenset({"application/pdf"})
    parser_name = "pdfium"

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        del payload
        blocks = tuple(Block(BlockKind.PARAGRAPH, f"Page {n}. {TEXT}", n) for n in (1, 2))
        facts = (PageFacts(1, len(TEXT), 0.0), PageFacts(2, len(TEXT), 0.0), PageFacts(3, 0, 1.0))
        return ParsedDocument(replace(meta, page_count=3), blocks, facts)


def two_readers(*, agree: bool = False) -> OcrDeps:
    """Two readers of page 3. They disagree on one number unless `agree`."""
    table = TABLE.replace("3.70", "3.10") if agree else TABLE
    answers = {
        (PageRoute.OCR_VLM, 3): (OcrRegion("table", table, (100, 300, 900, 500)),),
        (PageRoute.OCR_LITE, 3): TABLE_LINES,
    }
    return OcrDeps(ocr=FakeOcr(answers), renderer=FakePageRenderer())


def _who(*roles: str, user: uuid.UUID | str = OWNER, org: uuid.UUID = ORG) -> Principal:
    return Principal(user_id=str(user), org_id=org, groups=frozenset(), roles=frozenset(roles))


class World:
    """One organisation: Vault's fakes, the worker over them, and the API with its held store."""

    def __init__(self, tmp: Path, *, ocr: OcrDeps | None = None, hold: bool = True) -> None:
        self.retrieval = FakeRetrieval()
        self.queue = FakeIngestionQueue()
        self.chunks = FakeChunkRepository(self.retrieval, queue=self.queue)
        self.intake = FakeKnowledgeIntake(self.chunks, ORG, collections={TARIFFS.id: TARIFFS})
        self.objects = FakeObjectStore()
        self.manifest = tmp / "sources.json"
        self.review = FakeHeldReview(self.queue, self.chunks, ORG)
        self._tmp, self._hold = tmp, hold
        self.deps = self.worker(ocr or two_readers())

    def worker(self, ocr: OcrDeps) -> IngestionDeps:
        return build_worker_deps(
            org_id=ORG,
            worker="w1",
            queue=self.queue,
            intake=self.intake,
            chunks=self.chunks,
            objects=self.objects,
            embedder=FakeEmbedder(dim=1024),
            manifest=self.manifest,
            registry=ExtractorRegistry((ScannedTariff(),)),
            ocr=ocr,
            held=self.chunks if self._hold else None,
        )

    async def ingest(self, data: bytes = PDF, **job: object) -> IngestionJob:
        """Queue one file and run the worker on it."""
        object_id = await self.objects.put(data, mime="application/pdf", privacy_class="ORG")
        if self.objects.status[object_id] == "pending":
            await self.objects.record_verdict(
                object_id, "clean", move_to="ut-documents", engine="clamav:test"
            )
        self.intake.objects.add(object_id)
        fields: dict[str, object] = {
            "job_id": str(uuid.uuid4()),
            "collection_id": "Tariffs",
            "object_ref": str(object_id),
            "filename": "tariff.pdf",
            "doc_family_id": "tariff",
            "request_fingerprint": "a" * 64,
        } | job
        await self.deps.jobs.create(
            IngestionJob(**fields),  # type: ignore[arg-type] - test fields, typed by the dataclass
            idempotency_key=f"key-{uuid.uuid4()}",
        )
        done = await run_pending_job(self.deps)
        assert done is not None
        return done

    async def search(self) -> list[str]:
        hits = await self.retrieval.retrieve(
            RetrievalScope(ORG, frozenset({"field-staff"})),
            "tariff",
            [1.0] + [0.0] * 1023,
            datetime.now(UTC) + timedelta(days=1),
            k=50,
        )
        return [hit.content for hit in hits]

    def row(self, job: IngestionJob | str) -> IngestionJobRow:
        return self.queue.jobs[uuid.UUID(job if isinstance(job, str) else job.job_id)]

    def app(self, who: Principal | None, review: object | None = None) -> FastAPI:
        app = create_app(held_review=self.review if review is None else review)  # type: ignore[arg-type] - a port fake or stub
        app.state.dev_principal = who
        return app


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


async def _call(app: FastAPI, method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def _owner_caller(user: uuid.UUID = OWNER) -> Caller:
    return Caller(ORG, user, frozenset({"knowledge_owner"}))


# ----------------------------------------------------------------------------- the worker


async def test_a_digit_mismatch_is_held_in_vault_and_out_of_search_and_dedup(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="utinix.api.lens")
    done = await world.ingest()

    assert done.state is JobState.HELD
    row = world.row(done)
    assert (row.status, row.error_code, row.failure_detail, row.failure_retryable) == (
        "held",
        "low_quality",
        "digit_mismatch",
        False,
    )
    assert row.document_version_id is not None
    assert row.chunk_count == done.chunk_count > 0
    (finding,) = row.findings
    assert (finding.page, finding.missing, finding.extra) == (3, 1, 1)
    assert all(0.0 <= value <= 1.0 for value in finding.bbox)

    # Stored, but nowhere a reader or the dedup check looks.
    drafts = [c for c in world.retrieval.chunks if c.document_version_id == row.document_version_id]
    assert len(drafts) == row.chunk_count
    assert {c.status for c in drafts} == {"draft"}
    assert await world.search() == []
    assert await world.queue.quarantined(10) == []
    assert [job.id for job in await world.review.held(_owner_caller(), 10)] == [row.id]

    # The audit line is its own event, not a rejection, and carries no content.
    events = [r for r in caplog.records if r.name == "utinix.api.lens"]
    assert [r.getMessage() for r in events] == ["lens.document_held"]
    assert "3.70" not in caplog.text
    assert "3.10" not in caplog.text
    # The title is ready for the day an owner accepts: the API has no title to give.
    manifest = json.loads(world.manifest.read_text())
    assert str(row.document_version_id) in manifest


async def test_the_job_reads_back_as_held_with_the_pages_in_doubt(world: World) -> None:
    done = await world.ingest()
    job = to_job(world.row(done))
    assert job.state is JobState.HELD
    assert job.failure == FailureRecord(
        reason=FailureReason.LOW_QUALITY, detail_code="digit_mismatch", retryable=False, pages=(3,)
    )
    assert await world.deps.jobs.get(done.job_id) == job


async def test_an_accepted_draft_is_searchable_as_written_and_never_held_again(
    world: World,
) -> None:
    held = await world.ingest()
    assert await world.review.accept(_owner_caller(), uuid.UUID(held.job_id)) == "accepted"

    found = await world.search()
    assert len(found) == held.chunk_count
    assert any("3.70" in text for text in found), "exactly what was read; nothing is read again"
    row = world.row(held)
    assert (row.status, row.decision, row.error_code, row.failure_detail) == (
        "done",
        "accepted",
        None,
        None,
    )
    assert to_job(row).state is JobState.SUCCEEDED

    # The same bytes again: the family already holds this content, so nothing is held twice.
    again = await world.ingest()
    assert again.state is JobState.SUCCEEDED
    assert await world.review.held(_owner_caller(), 10) == []
    assert len(await world.search()) == held.chunk_count


async def test_a_rejected_draft_is_gone_and_the_same_file_would_be_held_again(
    world: World,
) -> None:
    held = await world.ingest()
    version = world.row(held).document_version_id
    assert await world.review.reject(_owner_caller(), uuid.UUID(held.job_id)) == "rejected"

    assert [c for c in world.retrieval.chunks if c.document_version_id == version] == []
    row = world.row(held)
    assert (row.status, row.decision) == ("rejected", "rejected")
    assert await world.queue.quarantined(10) == [], "a rejected job is not waiting for anyone"
    again = await world.ingest()
    assert again.state is JobState.HELD, "rejected content was never published, so no dedup"


async def test_a_clean_table_is_published_not_held(tmp_path: Path) -> None:
    world = World(tmp_path, ocr=two_readers(agree=True))
    done = await world.ingest()
    assert done.state is JobState.SUCCEEDED
    assert world.row(done).findings == ()
    assert await world.search()


async def test_without_a_held_store_the_document_is_refused_as_before(tmp_path: Path) -> None:
    world = World(tmp_path, hold=False)
    done = await world.ingest()
    assert done.state is JobState.QUARANTINED
    row = world.row(done)
    assert (row.status, row.failure_detail, row.findings) == ("quarantined", "digit_mismatch", ())
    assert world.retrieval.chunks == []


# --------------------------------------------------------------------------- the adapters


def _chunk() -> StoredChunk:
    return StoredChunk(
        ordinal=0,
        text="Slab 51-100: 3.70",
        breadcrumb=(),
        page=3,
        span=Span(0, 17),
        embedding=Embedding(dense=(0.1,) * 1024, sparse={}),
    )


def _table(page: int = 3, **changes: object) -> HeldTable:
    return replace(
        HeldTable(page=page, bbox=(0.1, 0.2, 0.9, 0.5), numbers=9, missing=1, extra=1), **changes
    )


@dataclass
class _Claim:
    """A held store whose worker "w1" holds a running job for the family, as a real run has."""

    world: World
    store: VaultHeldStore
    publications: Publications
    job_id: uuid.UUID

    async def write(self, findings: list[HeldTable], **meta: object) -> None:
        await self.store.write_held(
            collection_id=str(TARIFFS.id),
            doc_family_id="tariff",
            meta=replace(DocumentMeta(title="Tariff order", media_type="application/pdf"), **meta),
            chunks=[_chunk()],
            content_sha256="b" * 64,
            findings=findings,
        )


async def _claim(world: World, held: object | None = None) -> _Claim:
    object_id = await world.objects.put(PDF, mime="application/pdf", privacy_class="ORG")
    world.intake.objects.add(object_id)
    job = await world.deps.jobs.create(
        IngestionJob(
            job_id=str(uuid.uuid4()),
            collection_id="Tariffs",
            object_ref=str(object_id),
            doc_family_id="tariff",
            request_fingerprint="a" * 64,
        ),
        idempotency_key=f"key-{uuid.uuid4()}",
    )
    row = await world.queue.claim("w1")
    assert row is not None
    assert str(row.id) == job.job_id
    publications = Publications()
    publications.claim(str(TARIFFS.id), "tariff", row.id)
    store = VaultHeldStore(
        world.chunks if held is None else held,  # type: ignore[arg-type] - a port fake or stub
        world.intake,
        ORG,
        publications=publications,
        worker="w1",
    )
    return _Claim(world, store, publications, row.id)


async def test_the_held_store_writes_the_draft_and_tells_the_job_store(world: World) -> None:
    claim = await _claim(world)
    await claim.write([_table(7), _table(3), _table(3, unfinished=True)])

    row = world.queue.jobs[claim.job_id]
    assert (row.status, row.chunk_count) == ("held", 1)
    assert [(f.page, f.unfinished) for f in row.findings] == [(7, False), (3, False), (3, True)]
    assert to_job(row).failure is not None
    assert to_job(row).failure.pages == (3, 7)  # type: ignore[union-attr] - asserted above
    document_id, version, completed = claim.publications.take(str(TARIFFS.id), "tariff")
    assert (document_id, version, completed) == (row.document_id, row.document_version_id, True)
    assert await world.intake.version_with_content(TARIFFS.id, "tariff", "b" * 64) is None


@pytest.mark.parametrize("count", [0, MAX_HELD_FINDINGS + 1])
async def test_no_findings_or_too_many_to_review_is_a_refusal(world: World, count: int) -> None:
    claim = await _claim(world)
    with pytest.raises(IngestionError) as refused:
        await claim.write([_table(page) for page in range(1, count + 1)])
    assert (refused.value.reason, refused.value.detail_code) == (
        FailureReason.LOW_QUALITY,
        "digit_mismatch",
    )
    assert world.retrieval.chunks == []
    assert world.queue.jobs[claim.job_id].status == "running"


class _LostHolds:
    async def hold_version(self, *args: object, **kwargs: object) -> uuid.UUID:
        raise ClaimLostError("reaped")


async def test_a_lost_claim_holds_nothing_and_reports_the_loss(world: World) -> None:
    claim = await _claim(world, _LostHolds())
    with pytest.raises(ClaimLost):
        await claim.write([_table()])
    assert claim.publications.take(str(TARIFFS.id), "tariff") == (None, None, False)
    assert world.retrieval.chunks == []


async def test_the_fake_refuses_a_hold_by_a_worker_without_the_claim(world: World) -> None:
    claim = await _claim(world)
    document = await world.intake.family_document(TARIFFS.id, "tariff", "Tariff order")
    with pytest.raises(ClaimLostError):
        await world.chunks.hold_version(
            ORG,
            document,
            [NewChunk("Slab", [1.0] + [0.0] * 1023, frozenset({"field-staff"}))],
            datetime.now(UTC),
            hold=JobHold(claim.job_id, "w2", 1, (held_finding(_table()),)),
        )
    assert world.retrieval.chunks == []
    assert world.queue.jobs[claim.job_id].status == "running"


async def test_a_draft_that_could_never_be_accepted_is_a_typed_refusal(world: World) -> None:
    document = await world.intake.family_document(TARIFFS.id, "tariff", "Tariff order")
    await world.chunks.publish_version(
        ORG,
        document,
        [NewChunk("Slab", [1.0] + [0.0] * 1023, frozenset({"field-staff"}))],
        datetime(2026, 6, 1, tzinfo=UTC),
    )
    claim = await _claim(world)
    with pytest.raises(IngestionError) as refused:
        await claim.write([_table()], effective_from=datetime(2026, 4, 1, tzinfo=UTC).date())
    assert (refused.value.reason, refused.value.detail_code) == (
        FailureReason.CORRUPT,
        "backdated_version",
    )


def test_a_readers_geometry_is_brought_inside_the_page() -> None:
    table = HeldTable(
        page=2, bbox=(0.9, 1.2, 0.1, -0.1), numbers=-1, missing=2, extra=0, substitutions=-3
    )
    assert held_finding(table) == HeldFinding(
        page=2, bbox=(0.1, 0.0, 0.9, 1.0), numbers=0, missing=2, extra=0, substitutions=0
    )
    nan = held_finding(replace(table, bbox=(float("nan"), 0.0, 0.5, 0.5)))
    assert nan.bbox == (0.0, 0.0, 0.5, 0.5)


def _row(**fields: object) -> IngestionJobRow:
    base: dict[str, object] = {
        "id": uuid.uuid4(),
        "collection_id": TARIFFS.id,
        "object_id": uuid.uuid4(),
        "status": "held",
        "attempts": 1,
        "error_code": "low_quality",
        "failure_detail": "digit_mismatch",
        "failure_retryable": False,
        "findings": (held_finding(_table(7)), held_finding(_table(3))),
    } | fields
    return IngestionJobRow(**base)  # type: ignore[arg-type] - test fields, typed by the dataclass


def test_a_rejected_job_reads_as_a_refusal_lens_knows() -> None:
    held, rejected = to_job(_row()), to_job(_row(status="rejected", decision="rejected"))
    assert (held.state, rejected.state) == (JobState.HELD, JobState.QUARANTINED)
    assert held.failure == rejected.failure
    assert rejected.failure is not None
    assert (rejected.failure.detail_code, rejected.failure.pages) == ("digit_mismatch", (3, 7))


async def test_the_job_store_never_marks_a_job_held_without_its_draft(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    claim = await _claim(world)
    job = await world.deps.jobs.get(str(claim.job_id))
    assert job is not None
    failure = FailureRecord(FailureReason.LOW_QUALITY, "digit_mismatch", retryable=False)
    caplog.set_level(logging.WARNING, logger="utinix.api.lens")
    await world.deps.jobs.update(replace(job, state=JobState.HELD, failure=failure))

    assert world.queue.jobs[claim.job_id].status == "running", "no hold wrote a draft"
    assert "lens.job.not_held" in caplog.text


async def test_the_audit_log_names_a_hold_as_its_own_event(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="utinix.api.lens")
    failure = FailureRecord(FailureReason.LOW_QUALITY, "digit_mismatch", retryable=False)
    for event in ("document_held", "document_ingested", "document_rejected"):
        await LoggedAudit().record(
            AuditEntry(
                event=event,
                collection_id="c",
                doc_family_id="f",
                chunk_count=4,
                redaction_count=0,
                failure=failure if event != "document_ingested" else None,
            )
        )
    assert [record.getMessage() for record in caplog.records] == [
        "lens.document_held",
        "lens.document_ingested",
        "lens.document_rejected",
    ]


# ----------------------------------------------------------------------------- the routes


async def test_the_held_list_shows_reasons_and_pages_to_the_quarantine_lists_readers(
    world: World,
) -> None:
    held = await world.ingest()
    for role in ("knowledge_owner", "platform_admin", "auditor"):
        response = await _call(world.app(_who(role)), "GET", HELD_PATH)
        assert response.status_code == 200
        assert response.json() == {
            "items": [
                {
                    "job_id": held.job_id,
                    "collection_id": str(TARIFFS.id),
                    "state": "held",
                    "chunk_count": held.chunk_count,
                    "failures": [
                        {
                            "reason": "low_quality",
                            "detail_code": "digit_mismatch",
                            "retryable": False,
                            "pages": [3],
                        }
                    ],
                }
            ]
        }


@pytest.mark.parametrize(
    ("who", "status"),
    [(None, 401), (_who(), 403), (_who("employee"), 403), (_who("hr_admin"), 403)],
)
async def test_the_held_routes_are_never_open(
    world: World, who: Principal | None, status: int
) -> None:
    held = await world.ingest()
    app = world.app(who)
    for method, path in (
        ("GET", HELD_PATH),
        ("GET", f"/admin/v1/ingestions/{held.job_id}/findings"),
        ("POST", f"/admin/v1/ingestions/{held.job_id}/accept"),
        ("POST", f"/admin/v1/ingestions/{held.job_id}/reject"),
    ):
        response = await _call(app, method, path)
        assert response.status_code == status, path
        assert response.headers["content-type"].startswith("application/problem+json")
    assert world.row(held).status == "held"
    assert world.review.outbox == []


async def test_the_findings_are_places_and_counts_and_nothing_else(world: World) -> None:
    held = await world.ingest()
    path = f"/admin/v1/ingestions/{held.job_id}/findings"
    response = await _call(world.app(_who("auditor")), "GET", path)

    assert response.status_code == 200
    body = response.json()
    (finding,) = body.pop("findings")
    assert body == {"job_id": held.job_id, "state": "held"}
    assert set(finding) == {
        "page",
        "bbox",
        "numbers",
        "missing",
        "extra",
        "substitutions",
        "unfinished",
    }
    assert (finding["page"], finding["missing"], finding["extra"]) == (3, 1, 1)
    assert not any(isinstance(value, str) for value in finding.values()), "no text can travel"
    assert "3.70" not in response.text
    assert "3.10" not in response.text


async def test_an_owner_accepts_and_the_document_is_in_force(world: World) -> None:
    held = await world.ingest()
    app = world.app(_who("knowledge_owner"))

    response = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/accept")

    assert response.status_code == 200
    assert response.json() == {
        "job_id": held.job_id,
        "collection_id": str(TARIFFS.id),
        "state": "succeeded",
        "chunk_count": held.chunk_count,
        "failures": [],
    }
    assert len(await world.search()) == held.chunk_count
    assert (await _call(app, "GET", HELD_PATH)).json() == {"items": []}
    findings = await _call(app, "GET", f"/admin/v1/ingestions/{held.job_id}/findings")
    body = findings.json()
    assert (body["state"], body["decision"], len(body["findings"])) == ("succeeded", "accepted", 1)
    assert datetime.fromisoformat(body["decided_at"]).tzinfo is not None
    row = world.row(held)
    assert world.review.outbox == [
        (
            "audit.ingestion_accepted",
            {
                "job_id": held.job_id,
                "document_id": str(row.document_id),
                "document_version_id": str(row.document_version_id),
                "chunk_count": held.chunk_count,
                "finding_count": 1,
                "actor_id": str(OWNER),
            },
        )
    ]

    # Deciding is once.
    for decision in ("accept", "reject"):
        again = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/{decision}")
        assert (again.status_code, again.json()["code"]) == (409, "not_held")
    assert len(world.review.outbox) == 1
    assert len(await world.search()) == held.chunk_count


async def test_an_owner_rejects_and_the_draft_is_discarded(world: World) -> None:
    held = await world.ingest()
    app = world.app(_who("knowledge_owner"))

    response = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/reject")

    assert response.status_code == 200
    body = response.json()
    assert (body["job_id"], body["state"]) == (held.job_id, "quarantined")
    assert body["failures"][0]["detail_code"] == "digit_mismatch"
    assert world.retrieval.chunks == []
    assert (await _call(app, "GET", HELD_PATH)).json() == {"items": []}
    findings = await _call(app, "GET", f"/admin/v1/ingestions/{held.job_id}/findings")
    assert findings.json()["decision"] == "rejected"
    assert [topic for topic, _ in world.review.outbox] == ["audit.ingestion_rejected"]
    again = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/accept")
    assert (again.status_code, again.json()["code"]) == (409, "not_held")


async def test_a_job_that_was_never_held_cannot_be_decided(tmp_path: Path) -> None:
    world = World(tmp_path, ocr=two_readers(agree=True))
    done = await world.ingest()
    app = world.app(_who("knowledge_owner"))
    for decision in ("accept", "reject"):
        response = await _call(app, "POST", f"/admin/v1/ingestions/{done.job_id}/{decision}")
        assert (response.status_code, response.json()["code"]) == (409, "not_held")
    findings = await _call(app, "GET", f"/admin/v1/ingestions/{done.job_id}/findings")
    assert findings.json() == {"job_id": done.job_id, "state": "succeeded", "findings": []}


async def test_a_newer_version_in_force_refuses_the_older_draft(world: World) -> None:
    held = await world.ingest()
    row = world.row(held)
    assert row.document_id is not None
    await world.chunks.publish_version(  # the owner uploaded a clean copy meanwhile
        ORG,
        row.document_id,
        [NewChunk("Slab 51-100: 3.10", [1.0] + [0.0] * 1023, frozenset({"field-staff"}))],
        datetime.now(UTC),
    )
    app = world.app(_who("knowledge_owner"))

    response = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/accept")

    assert response.status_code == 409
    assert response.json()["code"] == "version_superseded"
    assert response.headers["content-type"].startswith("application/problem+json")
    assert await world.search() == ["Slab 51-100: 3.10"]
    assert world.row(held).status == "held", "a refusal changes nothing"
    assert world.review.outbox == []
    rejected = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/reject")
    assert rejected.status_code == 200


async def test_two_drafts_are_accepted_in_the_order_they_were_held(world: World) -> None:
    first = await world.ingest()
    world.deps = world.worker(two_readers())  # a fresh OCR script for the second file
    second = await world.ingest(PDF + b" second scan")
    app = world.app(_who("knowledge_owner"))

    newer = await _call(app, "POST", f"/admin/v1/ingestions/{second.job_id}/accept")
    older = await _call(app, "POST", f"/admin/v1/ingestions/{first.job_id}/accept")

    assert newer.status_code == 200
    assert (older.status_code, older.json()["code"]) == (409, "version_superseded")


@pytest.mark.parametrize("role", ["platform_admin", "auditor"])
async def test_a_reader_who_is_not_an_owner_cannot_decide(world: World, role: str) -> None:
    held = await world.ingest()
    app = world.app(_who(role))
    for decision in ("accept", "reject"):
        response = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/{decision}")
        assert (response.status_code, response.json()["code"]) == (403, "forbidden")
    assert world.row(held).status == "held"


async def test_another_organisation_cannot_see_or_decide(world: World) -> None:
    held = await world.ingest()
    stranger = world.app(_who("knowledge_owner", org=uuid.uuid4()))

    assert (await _call(stranger, "GET", HELD_PATH)).json() == {"items": []}
    for method, action in (("GET", "findings"), ("POST", "accept"), ("POST", "reject")):
        response = await _call(stranger, method, f"/admin/v1/ingestions/{held.job_id}/{action}")
        assert (response.status_code, response.json()["code"]) == (404, "job_not_found"), action
    assert world.row(held).status == "held"
    assert await world.search() == []
    assert world.review.outbox == []


async def test_the_decider_is_the_sessions_user_whatever_the_request_says(world: World) -> None:
    held = await world.ingest()
    forged = str(uuid.uuid4())
    response = await _call(
        world.app(_who("knowledge_owner", user=SECOND_OWNER)),
        "POST",
        f"/admin/v1/ingestions/{held.job_id}/accept",
        params={"decided_by": forged, "user_id": forged, "org_id": str(uuid.uuid4())},
        json={"decided_by": forged, "actor_id": forged, "roles": ["knowledge_owner"]},
        headers={"X-User-Id": forged},
    )
    assert response.status_code == 200
    ((_, payload),) = world.review.outbox
    assert payload["actor_id"] == str(SECOND_OWNER)
    assert forged not in json.dumps(payload)


async def test_a_body_cannot_lend_a_role(world: World) -> None:
    held = await world.ingest()
    response = await _call(
        world.app(_who("auditor")),
        "POST",
        f"/admin/v1/ingestions/{held.job_id}/accept",
        json={"roles": ["knowledge_owner"], "role": "knowledge_owner"},
    )
    assert response.status_code == 403
    assert world.row(held).status == "held"


async def test_the_person_who_started_the_ingestion_cannot_accept_it(world: World) -> None:
    held = await world.ingest()
    world.review.uploaded_by[uuid.UUID(held.job_id)] = OWNER
    path = f"/admin/v1/ingestions/{held.job_id}/accept"

    own = await _call(world.app(_who("knowledge_owner", user=OWNER)), "POST", path)
    assert (own.status_code, own.json()["code"]) == (403, "self_approval")
    assert await world.search() == []

    other = await _call(world.app(_who("knowledge_owner", user=SECOND_OWNER)), "POST", path)
    assert other.status_code == 200


async def test_the_dev_principals_name_becomes_a_stable_decider(world: World) -> None:
    held = await world.ingest()
    app = world.app(_who("knowledge_owner", user="dev"))
    response = await _call(app, "POST", f"/admin/v1/ingestions/{held.job_id}/reject")
    assert response.status_code == 200
    ((_, payload),) = world.review.outbox
    assert payload["actor_id"] == str(uuid.uuid5(ORG, "dev"))


@pytest.mark.parametrize("job_id", [str(uuid.uuid4()), "not-a-uuid"])
async def test_an_unknown_job_is_404_on_every_held_route(world: World, job_id: str) -> None:
    app = world.app(_who("knowledge_owner"))
    for method, action in (("GET", "findings"), ("POST", "accept"), ("POST", "reject")):
        response = await _call(app, method, f"/admin/v1/ingestions/{job_id}/{action}")
        assert (response.status_code, response.json()["code"]) == (404, "job_not_found")


async def test_held_is_a_list_not_a_job_named_held(world: World) -> None:
    """`/ingestions/held` must not fall into `/ingestions/{job_id}`, nor take over its ids."""
    app = world.app(_who("knowledge_owner"))
    assert (await _call(app, "GET", HELD_PATH)).json() == {"items": []}
    assert (await _call(app, "GET", QUARANTINE_PATH)).status_code == 200
    assert (await _call(app, "GET", f"{HELD_PATH}?limit=0")).status_code == 422
    assert (await _call(app, "GET", f"{HELD_PATH}?limit=201")).status_code == 422


async def test_without_a_database_the_held_routes_answer_503(world: World) -> None:
    held = await world.ingest()
    app = create_app()
    app.state.dev_principal = _who("knowledge_owner")
    for method, path in (
        ("GET", HELD_PATH),
        ("GET", f"/admin/v1/ingestions/{held.job_id}/findings"),
        ("POST", f"/admin/v1/ingestions/{held.job_id}/accept"),
        ("POST", f"/admin/v1/ingestions/{held.job_id}/reject"),
    ):
        response = await _call(app, method, path)
        assert (response.status_code, response.json()["code"]) == (
            503,
            "held_review_unavailable",
        )


@dataclass
class _Broken:
    """A held store whose every call fails the same way."""

    error: Exception

    async def held(self, caller: Caller, limit: int) -> list[IngestionJobRow]:
        raise self.error

    async def get(self, caller: Caller, job_id: uuid.UUID) -> IngestionJobRow | None:
        raise self.error

    async def accept(self, caller: Caller, job_id: uuid.UUID) -> ReviewOutcome:
        raise self.error

    async def reject(self, caller: Caller, job_id: uuid.UUID) -> ReviewOutcome:
        raise self.error


async def test_a_database_outage_is_503_not_500(world: World) -> None:
    app = world.app(_who("knowledge_owner"), _Broken(ConnectionError("down")))
    job_id = uuid.uuid4()
    for method, path in (
        ("GET", HELD_PATH),
        ("GET", f"/admin/v1/ingestions/{job_id}/findings"),
        ("POST", f"/admin/v1/ingestions/{job_id}/accept"),
        ("POST", f"/admin/v1/ingestions/{job_id}/reject"),
    ):
        response = await _call(app, method, path)
        assert (response.status_code, response.json()["code"]) == (
            503,
            "held_review_unavailable",
        )


async def test_the_databases_own_refusal_is_403(world: World) -> None:
    """The session says owner, the database says no (stale roles): the database wins (I-5)."""
    app = world.app(_who("knowledge_owner"), _Broken(PermissionError("no")))
    for decision in ("accept", "reject"):
        response = await _call(app, "POST", f"/admin/v1/ingestions/{uuid.uuid4()}/{decision}")
        assert (response.status_code, response.json()["code"]) == (403, "forbidden")


async def test_a_decision_is_logged_by_outcome_only(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    held = await world.ingest()
    caplog.set_level(logging.INFO, logger="utinix.api.ingestion")
    await _call(
        world.app(_who("knowledge_owner")), "POST", f"/admin/v1/ingestions/{held.job_id}/accept"
    )
    (record,) = [r for r in caplog.records if r.name == "utinix.api.ingestion"]
    assert record.getMessage() == "api.ingestion.held_decided"
    assert getattr(record, "utinix.outcome") == "accepted"
    assert held.job_id not in caplog.text
    assert str(OWNER) not in caplog.text


# ------------------------------------------------------------------- the fake's own rules


async def test_a_requested_start_date_is_kept_on_accept(world: World) -> None:
    """Parity with `accept_held_ingestion`: a requested date stands; only an unset one is now."""
    start = datetime(2026, 4, 1, tzinfo=UTC)
    dated = await world.ingest(effective_from=start.date())

    assert await world.review.accept(_owner_caller(), uuid.UUID(dated.job_id)) == "accepted"

    version = world.row(dated).document_version_id
    starts = {c.valid_from for c in world.retrieval.chunks if c.document_version_id == version}
    assert starts == {datetime.combine(start.date(), time.min, tzinfo=IST)}


async def test_the_fake_refuses_a_draft_whose_period_is_over(world: World) -> None:
    claim = await _claim(world)
    now = datetime.now(UTC)
    document = await world.intake.family_document(TARIFFS.id, "tariff", "Tariff order")
    await world.chunks.hold_version(
        ORG,
        document,
        [NewChunk("Slab", [1.0] + [0.0] * 1023, frozenset({"field-staff"}))],
        now - timedelta(hours=2),
        hold=JobHold(claim.job_id, "w1", 1, (held_finding(_table()),)),
        effective_to=now - timedelta(hours=1),
    )
    assert await world.review.accept(_owner_caller(), claim.job_id) == "window_ended"
    assert world.queue.jobs[claim.job_id].status == "held"
    assert await world.review.reject(_owner_caller(), claim.job_id) == "rejected"


async def test_the_fake_needs_a_user_and_the_owner_role_to_decide(world: World) -> None:
    held = await world.ingest()
    job_id = uuid.UUID(held.job_id)
    for caller in (
        Caller(ORG, None, frozenset({"knowledge_owner"})),
        Caller(ORG, uuid.uuid4(), frozenset({"platform_admin", "auditor"})),
        Caller(ORG, uuid.uuid4(), frozenset()),
    ):
        with pytest.raises(PermissionError):
            await world.review.accept(caller, job_id)
        with pytest.raises(PermissionError):
            await world.review.reject(caller, job_id)
    nobody = Caller(ORG, uuid.uuid4(), frozenset({"employee"}))
    assert await world.review.held(nobody, 10) == []
    assert await world.review.get(nobody, job_id) is None


# --------------------------------------------------------------------------- the wiring


def test_the_api_has_no_held_store_without_a_database() -> None:
    assert held_review_from_env({}) is None


def test_the_api_builds_its_held_store_from_the_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    review = object()

    def fake_engine(url: str) -> str:
        opened.append(url)
        return "engine"

    def fake_review(engine: object) -> object:
        assert engine == "engine"
        return review

    monkeypatch.setattr(server_main.vault, "create_engine", fake_engine)
    monkeypatch.setattr(server_main.vault, "create_held_review", fake_review)
    assert held_review_from_env({"UTINIX_DATABASE_URL": "postgresql+psycopg://x/y"}) is review
    assert opened == ["postgresql+psycopg://x/y"]
