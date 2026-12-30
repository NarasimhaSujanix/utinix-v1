"""Migration 0022 on real Postgres: a held draft, and an owner's accept or reject (ADR 0032).

The worker login holds, the API login reads and decides. Row-level security and the two
SECURITY DEFINER functions are the authority: the tests never pre-check a role in Python.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from tests.db_fixtures import alembic_config
from tests.unit.test_api_held_ingestion import ScannedTariff, two_readers
from utinix.api.lens_adapters import build_worker_deps, to_job
from utinix.cortex.fakes import FakeEmbedder
from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    ExtractorRegistry,
    FailureReason,
    JobState,
    PageFacts,
    ParsedDocument,
    run_pending_job,
)
from utinix.vault.api import (
    create_chunk_repository,
    create_held_review,
    create_held_versions,
    create_ingestion_queue,
    create_knowledge_intake,
    create_object_store,
    create_retrieval,
)
from utinix.vault.internal.objects import LocalObjectStore
from utinix.vault.ports import (
    Caller,
    ClaimLostError,
    HeldFinding,
    JobHold,
    NewChunk,
    NewIngestionJob,
    RetrievalScope,
    held_findings_json,
)

pytestmark = pytest.mark.integration

OWNER = ("knowledge_owner",)
DENSE = [1.0] + [0.0] * 1023
AS_OF = datetime(2100, 1, 1, tzinfo=UTC)  # after any acceptance
FINDINGS = (
    HeldFinding(page=3, bbox=(0.1, 0.2, 0.9, 0.6), numbers=40, missing=2, extra=1),
    HeldFinding(page=7, bbox=(0.0, 0.5, 1.0, 1.0), numbers=12, missing=0, extra=0, unfinished=True),
)


def chunk(content: str) -> NewChunk:
    return NewChunk(content, DENSE, frozenset({"field-staff"}), clause_key="4.2")


def sha(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


@dataclass(frozen=True)
class World:
    """One organisation, one collection and one document family, seen through both logins."""

    api: AsyncEngine
    worker: AsyncEngine
    root: Engine
    org_id: uuid.UUID
    collection: uuid.UUID
    tmp: Path

    def owner(self, user: uuid.UUID | None = None) -> Caller:
        return Caller(self.org_id, user or uuid.uuid4(), frozenset(OWNER))

    async def document(self) -> uuid.UUID:
        intake = create_knowledge_intake(self.worker, self.org_id)
        return await intake.family_document(self.collection, "tariff", "Tariff order")

    async def publish(self, content: str, start: datetime) -> uuid.UUID:
        return await create_chunk_repository(self.worker).publish_version(
            self.org_id, await self.document(), [chunk(content)], start, sha256=sha(content)
        )

    async def running_job(self, key: str) -> uuid.UUID:
        """A queued job, claimed by worker `w1`."""
        object_id = await create_object_store(self.api, self.org_id, self.tmp).put(
            key.encode(), mime="application/pdf", privacy_class="ORG"
        )
        job = await create_ingestion_queue(self.api, self.org_id, OWNER).create(
            NewIngestionJob(
                collection_id=self.collection,
                object_id=object_id,
                idempotency_key=key,
                request_fingerprint=sha(key),
                doc_family_id="tariff",
                source_ext="pdf",
                max_attempts=4,
            )
        )
        claimed = await create_ingestion_queue(self.worker, self.org_id).claim("w1")
        assert claimed is not None
        assert claimed.id == job.id
        return job.id

    async def hold(
        self,
        content: str,
        key: str,
        *,
        worker: str = "w1",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """Hold `content` as a draft of the family. Returns (job id, draft version id)."""
        job_id = await self.running_job(key)
        version = await create_held_versions(self.worker).hold_version(
            self.org_id,
            await self.document(),
            [chunk(content)],
            start or datetime.now(UTC) - timedelta(seconds=1),
            hold=JobHold(job_id, worker, 1, FINDINGS),
            sha256=sha(content),
            effective_to=end,
        )
        return job_id, version

    async def search(self) -> set[str]:
        scope = RetrievalScope(self.org_id, frozenset({"field-staff"}))
        hits = await create_retrieval(self.api).retrieve(scope, "tariff", DENSE, AS_OF)
        return {hit.content for hit in hits}

    async def known(self, content: str) -> bool:
        intake = create_knowledge_intake(self.worker, self.org_id)
        found = await intake.version_with_content(self.collection, "tariff", sha(content))
        return found is not None

    def scalar(self, statement: str, **params: object) -> object:
        with self.root.begin() as conn:
            return conn.execute(text(statement), params).scalar_one()

    def audit(self, job_id: uuid.UUID) -> list[tuple[str, dict[str, object]]]:
        with self.root.begin() as conn:
            rows = conn.execute(
                text(
                    "SELECT topic, payload FROM ops.outbox WHERE payload->>'job_id' = :j "
                    "ORDER BY created_at"
                ),
                {"j": str(job_id)},
            )
            return [(row.topic, dict(row.payload)) for row in rows]


@pytest.fixture
def world(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, migrated_engine: Engine, tmp_path: Path
) -> World:
    org_id, collection = uuid.uuid4(), uuid.uuid4()
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                "default_audience) VALUES (:c, :o, 'Tariffs', 'ORG', '{field-staff}')"
            ),
            {"c": collection, "o": org_id},
        )
    return World(api_engine, worker_engine, migrated_engine, org_id, collection, tmp_path)


async def test_a_held_draft_is_hidden_until_an_owner_accepts_it(world: World) -> None:
    old = await world.publish("tariff 2025", datetime(2025, 4, 1, tzinfo=UTC))
    job_id, draft = await world.hold("tariff 2026", "k-accept")
    review, owner = create_held_review(world.api), world.owner()

    # Held: on the job with its findings, and nowhere a reader or the dedup check looks.
    assert await world.search() == {"tariff 2025"}
    assert not await world.known("tariff 2026")
    assert await world.known("tariff 2025")
    held = await review.held(owner, 10)
    assert [(job.id, job.status, job.document_version_id) for job in held] == [
        (job_id, "held", draft)
    ]
    job = held[0]
    assert (job.error_code, job.failure_detail, job.failure_retryable) == (
        "low_quality",
        "digit_mismatch",
        False,
    )
    assert (job.findings, job.chunk_count, job.decision) == (FINDINGS, 1, None)
    assert await create_ingestion_queue(world.api, world.org_id, OWNER).quarantined(10) == []

    assert await review.accept(owner, job_id) == "accepted"

    # In force exactly as written, and the old version is closed at that instant.
    assert await world.search() == {"tariff 2026"}
    assert await world.known("tariff 2026")
    assert not await world.known("tariff 2025")
    done = await review.get(owner, job_id)
    assert done is not None
    assert (done.status, done.decision, done.error_code, done.failure_detail) == (
        "done",
        "accepted",
        None,
        None,
    )
    assert done.decided_at is not None
    assert done.findings == FINDINGS, "the findings stay on the job as the record of why"
    assert await review.held(owner, 10) == []
    assert world.scalar(
        "SELECT upper(o.valid) = lower(n.valid) AND n.status = 'effective' "
        "AND n.approved_by = :u AND upper_inf(n.valid) "
        "FROM knowledge.document_version o, knowledge.document_version n "
        "WHERE o.id = :o AND n.id = :n",
        o=old,
        n=draft,
        u=owner.user_id,
    )
    assert world.scalar(
        "SELECT decided_by FROM knowledge.ingestion_job WHERE id = :j", j=job_id
    ) == (owner.user_id)
    assert world.audit(job_id) == [
        (
            "audit.ingestion_accepted",
            {
                "job_id": str(job_id),
                "document_id": str(done.document_id),
                "document_version_id": str(draft),
                "chunk_count": 1,
                "finding_count": 2,
                "actor_id": str(owner.user_id),
            },
        )
    ]

    # Deciding is once: the job is no longer held.
    assert await review.accept(owner, job_id) == "not_held"
    assert await review.reject(owner, job_id) == "not_held"
    assert await world.search() == {"tariff 2026"}
    assert len(world.audit(job_id)) == 1


async def test_the_worker_holds_a_doubtful_table_and_the_api_reads_it_back(world: World) -> None:
    """The Lens worker over the real adapters: read, masked, embedded, held, then accepted."""
    objects = create_object_store(world.api, world.org_id, world.tmp)
    object_id = await objects.put(b"%PDF-1.7 scan", mime="application/pdf", privacy_class="ORG")
    scanner = LocalObjectStore(world.worker, world.org_id, world.tmp, roles=("scanner",))
    await scanner.record_verdict(object_id, "clean", move_to="ut-documents", engine="clamav:test")
    queued = await create_ingestion_queue(world.api, world.org_id, OWNER).create(
        NewIngestionJob(
            collection_id=world.collection,
            object_id=object_id,
            idempotency_key="k-worker",
            request_fingerprint=sha("k-worker"),
            doc_family_id="tariff",
            source_ext="pdf",
            max_attempts=4,
        )
    )
    deps = build_worker_deps(
        org_id=world.org_id,
        worker="w1",
        queue=create_ingestion_queue(world.worker, world.org_id),
        intake=create_knowledge_intake(world.worker, world.org_id),
        chunks=create_chunk_repository(world.worker),
        objects=create_object_store(world.worker, world.org_id, world.tmp),
        embedder=FakeEmbedder(dim=1024),
        registry=ExtractorRegistry((ScannedTariff(),)),
        ocr=two_readers(),
        held=create_held_versions(world.worker),
    )

    done = await run_pending_job(deps)

    assert done is not None
    assert (done.job_id, done.state) == (str(queued.id), JobState.HELD)
    review, owner = create_held_review(world.api), world.owner()
    (row,) = await review.held(owner, 10)
    assert (row.id, row.status, row.chunk_count) == (queued.id, "held", done.chunk_count)
    (finding,) = row.findings
    assert (finding.page, finding.missing, finding.extra) == (3, 1, 1)
    job = to_job(row)
    assert job.state is JobState.HELD
    assert job.failure is not None
    assert (job.failure.detail_code, job.failure.pages) == ("digit_mismatch", (3,))
    assert await world.search() == set()

    assert await review.accept(owner, queued.id) == "accepted"
    found = await world.search()
    assert len(found) == done.chunk_count
    assert any("3.70" in content for content in found), "as read; nothing is read again"


async def test_a_personal_data_hold_has_no_findings_and_is_accepted_like_any_other(
    world: World,
) -> None:
    """Migration 0034: a collection that holds personal data for review (AD-KN-02)."""
    job_id = await world.running_job("k-personal")
    draft = await create_held_versions(world.worker).hold_version(
        world.org_id,
        await world.document(),
        [chunk("tariff 2026 [masked]")],
        datetime.now(UTC) - timedelta(seconds=1),
        hold=JobHold(job_id, "w1", 1, (), personal_data=True),
        sha256=sha("tariff 2026 [masked]"),
    )
    assert await world.search() == set()
    review, owner = create_held_review(world.api), world.owner()
    (row,) = await review.held(owner, 10)
    assert (row.id, row.document_version_id, row.findings) == (job_id, draft, ())
    assert (row.error_code, row.failure_detail, row.failure_retryable) == (
        "personal_data",
        "personal_data_review",
        False,
    )
    assert world.scalar(
        "SELECT findings IS NULL FROM knowledge.ingestion_job WHERE id = :j", j=job_id
    )
    job = to_job(row)
    assert job.state is JobState.HELD
    assert job.failure is not None
    assert (job.failure.reason, job.failure.pages) == (FailureReason.PERSONAL_DATA, ())

    assert await review.accept(owner, job_id) == "accepted"
    assert await world.search() == {"tariff 2026 [masked]"}
    [(topic, payload)] = world.audit(job_id)
    assert (topic, payload["finding_count"]) == ("audit.ingestion_accepted", None)


async def test_a_hold_without_findings_needs_the_personal_data_reason(world: World) -> None:
    job_id = await world.running_job("k-no-findings")
    with pytest.raises(ValueError, match="no findings"):
        await create_held_versions(world.worker).hold_version(
            world.org_id,
            await world.document(),
            [chunk("tariff 2026")],
            datetime.now(UTC) - timedelta(seconds=1),
            hold=JobHold(job_id, "w1", 1, FINDINGS, personal_data=True),
        )
    digit, _ = await world.hold("tariff 2027", "k-digit")
    # A digit-mismatch hold cannot lose its findings, and no other reason may go without them.
    for statement in (
        "UPDATE knowledge.ingestion_job SET findings = NULL WHERE id = :j",
        "UPDATE knowledge.ingestion_job SET findings = NULL, error_code = 'personal_data' "
        "WHERE id = :j",
    ):
        with pytest.raises(IntegrityError), world.root.begin() as conn:
            conn.execute(text(statement), {"j": digit})


class FormWithAPhone:
    """A PDF parser stub: one page of text with a phone number Shield masks."""

    media_types = frozenset({"application/pdf"})
    parser_name = "pdfium"

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        del payload
        text_ = "Call the consumer on 9876543210 about the revised tariff. " * 4
        return ParsedDocument(
            replace(meta, page_count=1),
            (Block(BlockKind.PARAGRAPH, text_, 1),),
            (PageFacts(1, len(text_), 0.0),),
        )


async def test_the_worker_holds_a_masked_document_in_a_collection_that_holds_them(
    world: World,
) -> None:
    """The collection's rule is read when the job is claimed, then Lens holds what Shield masked."""
    with world.root.begin() as conn:
        conn.execute(
            text("UPDATE knowledge.collection SET personal_data = 'hold' WHERE id = :c"),
            {"c": world.collection},
        )
    objects = create_object_store(world.api, world.org_id, world.tmp)
    object_id = await objects.put(b"%PDF-1.7 form", mime="application/pdf", privacy_class="ORG")
    scanner = LocalObjectStore(world.worker, world.org_id, world.tmp, roles=("scanner",))
    await scanner.record_verdict(object_id, "clean", move_to="ut-documents", engine="clamav:test")
    queued = await create_ingestion_queue(world.api, world.org_id, OWNER).create(
        NewIngestionJob(
            collection_id=world.collection,
            object_id=object_id,
            idempotency_key="k-personal-worker",
            request_fingerprint=sha("k-personal-worker"),
            doc_family_id="form",
            source_ext="pdf",
        )
    )
    deps = build_worker_deps(
        org_id=world.org_id,
        worker="w1",
        queue=create_ingestion_queue(world.worker, world.org_id),
        intake=create_knowledge_intake(world.worker, world.org_id),
        chunks=create_chunk_repository(world.worker),
        objects=create_object_store(world.worker, world.org_id, world.tmp),
        embedder=FakeEmbedder(dim=1024),
        registry=ExtractorRegistry((FormWithAPhone(),)),
        held=create_held_versions(world.worker),
    )

    done = await run_pending_job(deps)

    assert done is not None
    assert (done.job_id, done.state) == (str(queued.id), JobState.HELD)
    assert await world.search() == set()
    review, owner = create_held_review(world.api), world.owner()
    (row,) = await review.held(owner, 10)
    assert (row.id, row.error_code, row.findings) == (queued.id, "personal_data", ())
    assert await review.accept(owner, queued.id) == "accepted"
    found = await world.search()
    assert found
    assert not any("9876543210" in content for content in found)  # masked, never unmasked


async def test_reject_discards_the_draft_and_leaves_the_version_in_force(world: World) -> None:
    await world.publish("tariff 2025", datetime(2025, 4, 1, tzinfo=UTC))
    job_id, draft = await world.hold("tariff 2026", "k-reject")
    review, owner = create_held_review(world.api), world.owner()

    assert await review.reject(owner, job_id) == "rejected"

    assert await world.search() == {"tariff 2025"}
    assert not await world.known("tariff 2026")
    assert world.scalar(
        "SELECT (SELECT count(*) FROM knowledge.chunk WHERE document_version_id = :v) "
        "+ (SELECT count(*) FROM knowledge.clause WHERE document_version_id = :v)",
        v=draft,
    ) == (0)
    assert world.scalar("SELECT status FROM knowledge.document_version WHERE id = :v", v=draft) == (
        "withdrawn"
    )
    job = await review.get(owner, job_id)
    assert job is not None
    assert (job.status, job.decision, job.failure_detail) == (
        "rejected",
        "rejected",
        "digit_mismatch",
    )
    assert await review.held(owner, 10) == []
    assert await create_ingestion_queue(world.api, world.org_id, OWNER).quarantined(10) == []
    assert [topic for topic, _ in world.audit(job_id)] == ["audit.ingestion_rejected"]
    assert await review.reject(owner, job_id) == "not_held"
    assert await review.accept(owner, job_id) == "not_held"

    # The family still takes a later version: a rejected draft blocks nothing.
    await world.publish("tariff 2027", datetime.now(UTC))
    assert await world.search() == {"tariff 2027"}


async def test_a_worker_that_lost_its_claim_writes_nothing(world: World) -> None:
    job_id = await world.running_job("k-lost")
    document = await world.document()
    with pytest.raises(ClaimLostError):
        await create_held_versions(world.worker).hold_version(
            world.org_id,
            document,
            [chunk("tariff 2026")],
            datetime.now(UTC),
            hold=JobHold(job_id, "w2", 1, FINDINGS),
            sha256=sha("tariff 2026"),
        )
    assert world.scalar(
        "SELECT (SELECT count(*) FROM knowledge.document_version WHERE document_id = :d) "
        "+ (SELECT count(*) FROM knowledge.chunk WHERE org_id = :o)",
        d=document,
        o=world.org_id,
    ) == (0)
    job = await create_ingestion_queue(world.worker, world.org_id).get(job_id)
    assert job is not None
    assert (job.status, job.findings, job.document_version_id) == ("running", (), None)


async def test_a_newer_version_in_force_refuses_the_older_draft(world: World) -> None:
    await world.publish("tariff 2025", datetime(2025, 4, 1, tzinfo=UTC))
    job_id, draft = await world.hold("tariff 2026 scanned", "k-superseded")
    await world.publish("tariff 2026 clean", datetime.now(UTC))  # the owner uploaded a clean copy
    review, owner = create_held_review(world.api), world.owner()

    assert await review.accept(owner, job_id) == "version_superseded"

    # A refusal changes nothing: still held, still a draft, the clean copy still in force.
    assert await world.search() == {"tariff 2026 clean"}
    job = await review.get(owner, job_id)
    assert job is not None
    assert (job.status, job.decision) == ("held", None)
    assert world.scalar("SELECT status FROM knowledge.document_version WHERE id = :v", v=draft) == (
        "draft"
    )
    assert world.audit(job_id) == []
    assert await review.reject(owner, job_id) == "rejected"


async def test_two_drafts_are_accepted_in_the_order_they_were_held(world: World) -> None:
    first, _ = await world.hold("tariff draft one", "k-one")
    second, _ = await world.hold("tariff draft two", "k-two")
    review, owner = create_held_review(world.api), world.owner()

    assert await review.accept(owner, second) == "accepted"
    assert await review.accept(owner, first) == "version_superseded"
    assert await world.search() == {"tariff draft two"}


async def test_a_requested_start_date_is_kept_and_never_back_dates(world: World) -> None:
    await world.publish("tariff 2025", datetime(2025, 4, 1, tzinfo=UTC))
    start = datetime(2026, 4, 1, tzinfo=UTC)
    job_id, draft = await world.hold("tariff 2026", "k-dated", start=start)
    with world.root.begin() as conn:  # the admin asked for this date when queueing
        conn.execute(
            text("UPDATE knowledge.ingestion_job SET effective_from = :d WHERE id = :j"),
            {"d": start.date(), "j": job_id},
        )
    review, owner = create_held_review(world.api), world.owner()
    assert await review.accept(owner, job_id) == "accepted"
    assert world.scalar(
        "SELECT lower(valid) FROM knowledge.document_version WHERE id = :v", v=draft
    ) == (start)


async def test_a_draft_whose_period_is_over_is_refused(world: World) -> None:
    now = datetime.now(UTC)
    job_id, _ = await world.hold(
        "tariff interim", "k-ended", start=now - timedelta(hours=2), end=now - timedelta(hours=1)
    )
    review, owner = create_held_review(world.api), world.owner()
    assert await review.accept(owner, job_id) == "window_ended"
    assert await world.search() == set()
    assert await review.reject(owner, job_id) == "rejected"


async def test_another_organisation_cannot_see_or_decide(world: World) -> None:
    job_id, _ = await world.hold("tariff 2026", "k-org")
    review = create_held_review(world.api)
    stranger = Caller(uuid.uuid4(), uuid.uuid4(), frozenset(OWNER))

    assert await review.held(stranger, 10) == []
    assert await review.get(stranger, job_id) is None
    assert await review.accept(stranger, job_id) == "not_found"
    assert await review.reject(stranger, job_id) == "not_found"

    job = await review.get(world.owner(), job_id)
    assert job is not None
    assert job.status == "held"
    assert world.audit(job_id) == []
    stranger_scope = RetrievalScope(stranger.org_id, frozenset({"field-staff"}))
    assert await create_retrieval(world.api).retrieve(stranger_scope, "tariff", DENSE, AS_OF) == []


@pytest.mark.parametrize(
    "roles",
    [(), ("platform_admin",), ("auditor",), ("hr_admin", "employee")],
    ids=["no-role", "platform-admin", "auditor", "other-roles"],
)
async def test_only_a_knowledge_owner_decides(world: World, roles: tuple[str, ...]) -> None:
    job_id, _ = await world.hold("tariff 2026", f"k-role-{'-'.join(roles)}")
    review = create_held_review(world.api)
    caller = Caller(world.org_id, uuid.uuid4(), frozenset(roles))

    with pytest.raises(PermissionError):
        await review.accept(caller, job_id)
    with pytest.raises(PermissionError):
        await review.reject(caller, job_id)

    # The quarantine list's readers see the held list; everyone else sees nothing (RLS).
    can_read = bool({"platform_admin", "auditor"} & set(roles))
    assert [job.id for job in await review.held(caller, 10)] == ([job_id] if can_read else [])
    assert (await review.get(caller, job_id) is not None) is can_read
    assert await world.search() == set()


async def test_a_decision_needs_a_user_from_the_session(world: World) -> None:
    job_id, _ = await world.hold("tariff 2026", "k-nobody")
    nobody = Caller(world.org_id, None, frozenset(OWNER))
    with pytest.raises(PermissionError):
        await create_held_review(world.api).accept(nobody, job_id)


async def test_the_person_who_started_the_ingestion_cannot_accept_it(world: World) -> None:
    uploader = uuid.uuid4()
    job_id = await world.running_job("k-four-eyes")
    with world.root.begin() as conn:  # nothing fills created_by yet; the schema is ready for it
        conn.execute(
            text("UPDATE knowledge.ingestion_job SET created_by = :u WHERE id = :j"),
            {"u": uploader, "j": job_id},
        )
    await create_held_versions(world.worker).hold_version(
        world.org_id,
        await world.document(),
        [chunk("tariff 2026")],
        datetime.now(UTC) - timedelta(seconds=1),
        hold=JobHold(job_id, "w1", 1, FINDINGS),
    )
    review = create_held_review(world.api)

    assert await review.accept(world.owner(uploader), job_id) == "self_approval"
    assert await world.search() == set()
    assert await review.accept(world.owner(), job_id) == "accepted"
    assert await world.search() == {"tariff 2026"}


async def test_each_login_runs_only_its_own_half(world: World) -> None:
    job_id, draft = await world.hold("tariff 2026", "k-grants")
    findings = held_findings_json(FINDINGS)
    async with world.api.begin() as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(
                text("SELECT knowledge.hold_ingestion_job(:j, 'w1', :v, 1, CAST(:f AS jsonb))"),
                {"j": job_id, "v": draft, "f": findings},
            )
    async with world.worker.begin() as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("SELECT knowledge.accept_held_ingestion(:j)"), {"j": job_id})
    async with world.worker.begin() as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("SELECT knowledge.reject_held_ingestion(:j)"), {"j": job_id})
    # The API still cannot touch a chunk itself: only the two functions can.
    async with world.api.begin() as conn:
        await conn.execute(
            text("SELECT ops.set_request_context(:o, :u, '{}', '{knowledge_owner}')"),
            {"o": world.org_id, "u": uuid.uuid4()},
        )
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(
                text(
                    "UPDATE knowledge.chunk SET status = 'effective' WHERE document_version_id = :v"
                ),
                {"v": draft},
            )


async def test_hold_refuses_a_version_that_is_not_a_draft(world: World) -> None:
    live = await world.publish("tariff 2025", datetime(2025, 4, 1, tzinfo=UTC))
    job_id = await world.running_job("k-not-draft")
    async with world.worker.begin() as conn:
        await conn.execute(
            text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"), {"o": world.org_id}
        )
        with pytest.raises(DBAPIError, match="must be drafts"):
            await conn.execute(
                text("SELECT knowledge.hold_ingestion_job(:j, 'w1', :v, 1, CAST(:f AS jsonb))"),
                {"j": job_id, "v": live, "f": held_findings_json(FINDINGS)},
            )


GOOD = {
    "page": 1,
    "bbox": [0, 0.25, 1, 0.5],
    "numbers": 9,
    "missing": 0,
    "extra": 0,
    "substitutions": 1,
    "unfinished": False,
}


@pytest.mark.parametrize(
    ("findings", "valid"),
    [
        ([GOOD], True),
        ([], False),
        ({"page": 1}, False),
        ([GOOD | {"page": "1"}], False),
        ([GOOD | {"page": 0}], False),
        ([GOOD | {"page": 1.5}], False),
        ([GOOD | {"numbers": -1}], False),
        ([GOOD | {"numbers": "40"}], False),
        ([GOOD | {"unfinished": "no"}], False),
        ([GOOD | {"bbox": [0, 0, 1]}], False),
        ([GOOD | {"bbox": [0, 0, 1, 1.01]}], False),
        ([GOOD | {"bbox": [0, 0, 1, "1"]}], False),
        ([GOOD | {"text": "12,500"}], False),  # an extra key is where text would travel
        ([{k: v for k, v in GOOD.items() if k != "substitutions"}], False),
        ([GOOD] * 500, True),
        ([GOOD] * 501, False),
        ("a string", False),
        (None, False),
    ],
)
def test_findings_take_numbers_and_places_only(
    migrated_engine: Engine, findings: object, valid: bool
) -> None:
    with migrated_engine.begin() as conn:
        result = conn.execute(
            text("SELECT knowledge.valid_held_findings(CAST(:f AS jsonb))"),
            {"f": json.dumps(findings)},
        ).scalar_one()
    assert result is valid


async def test_the_table_refuses_findings_with_text_and_a_half_made_decision(world: World) -> None:
    job_id, _ = await world.hold("tariff 2026", "k-check")
    bad = json.dumps([GOOD | {"numbers": "12,500"}])
    for statement, params in (
        (
            "UPDATE knowledge.ingestion_job SET findings = CAST(:f AS jsonb) WHERE id = :j",
            {"f": bad},
        ),
        ("UPDATE knowledge.ingestion_job SET findings = NULL WHERE id = :j", {}),
        ("UPDATE knowledge.ingestion_job SET decision = 'accepted' WHERE id = :j", {}),
        ("UPDATE knowledge.ingestion_job SET status = 'rejected' WHERE id = :j", {}),
    ):
        with pytest.raises(IntegrityError), world.root.begin() as conn:
            conn.execute(text(statement), {"j": job_id, **params})


async def test_downgrade_turns_held_jobs_back_into_refusals(
    pg_container: PostgresContainer, migrated_engine: Engine, tmp_path: Path
) -> None:
    """Rollback with held and rejected jobs in the table: the escape hatch must not jam."""
    with migrated_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text("DROP DATABASE IF EXISTS held_rollback"))
        c.execute(text("CREATE DATABASE held_rollback"))
    url = pg_container.get_connection_url().rsplit("/", 1)[0] + "/held_rollback"
    root, admin = create_engine(url), create_async_engine(url)
    try:
        _migrate(root, lambda config: command.upgrade(config, "head"))
        org_id, collection = uuid.uuid4(), uuid.uuid4()
        with root.begin() as conn:
            conn.execute(
                text("INSERT INTO knowledge.collection VALUES (:c, :o, 'Tariffs', 'ORG')"),
                {"c": collection, "o": org_id},
            )
        world = World(admin, admin, root, org_id, collection, tmp_path)
        waiting, waiting_draft = await world.hold("tariff waiting", "k-waiting")
        refused, _ = await world.hold("tariff refused", "k-refused")
        taken, taken_draft = await world.hold("tariff taken", "k-taken")
        review, owner = create_held_review(admin), world.owner()
        assert await review.reject(owner, refused) == "rejected"
        assert await review.accept(owner, taken) == "accepted"
        await admin.dispose()

        _migrate(root, lambda config: command.downgrade(config, "0021_chunk_page_breadcrumb"))

        with root.begin() as conn:
            jobs = conn.execute(
                text("SELECT id, status, error_code, failure_detail FROM knowledge.ingestion_job")
            )
            assert {row.id: tuple(row)[1:] for row in jobs} == {
                waiting: ("quarantined", "low_quality", "digit_mismatch"),
                refused: ("quarantined", "low_quality", "digit_mismatch"),
                taken: ("done", None, None),  # accepted is an ordinary published version
            }
            versions = conn.execute(
                text(
                    "SELECT v.id, v.status, (SELECT count(*) FROM knowledge.chunk c "
                    "WHERE c.document_version_id = v.id) FROM knowledge.document_version v "
                    "WHERE v.id IN (:w, :t)"
                ),
                {"w": waiting_draft, "t": taken_draft},
            )
            assert {row[0]: tuple(row)[1:] for row in versions} == {
                waiting_draft: ("withdrawn", 0),
                taken_draft: ("effective", 1),
            }
            columns = conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'knowledge' AND table_name = 'ingestion_job'"
                )
            ).scalars()
            assert not {"findings", "decision", "decided_by", "decided_at"} & set(columns)
            forced = conn.execute(
                text(
                    "SELECT bool_and(relforcerowsecurity) FROM pg_class WHERE oid IN "
                    "('knowledge.ingestion_job'::regclass, 'knowledge.document_version'::regclass, "
                    "'knowledge.clause'::regclass, 'knowledge.chunk'::regclass)"
                )
            ).scalar_one()
            assert forced, "row-level security is forced again after the downgrade"

        _migrate(root, lambda config: command.upgrade(config, "head"))  # and it applies again
    finally:
        await admin.dispose()
        root.dispose()
        with migrated_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text("DROP DATABASE IF EXISTS held_rollback WITH (FORCE)"))


def _migrate(engine: Engine, step: Callable[[Config], None]) -> None:
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        step(config)
