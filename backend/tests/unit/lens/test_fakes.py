"""The fakes carry production semantics, or the unit suite proves nothing."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.lens.internal.failures import FailureReason, FailureRecord
from utinix.lens.internal.model import DocumentMeta
from utinix.lens.ports import AuditEntry, IngestionJob, JobState, StoredMatch


def _meta() -> DocumentMeta:
    return DocumentMeta(title="t", media_type="text/plain")


def _job(job_id: str = "j1") -> IngestionJob:
    return IngestionJob(
        job_id=job_id,
        collection_id="c1",
        object_ref="o1",
        doc_family_id=None,
        state=JobState.PENDING,
    )


async def test_fake_object_store_returns_what_was_put_there() -> None:
    store = FakeObjectStore({"o1": b"payload"})
    assert await store.fetch("o1") == b"payload"


async def test_fake_object_store_raises_for_a_missing_object() -> None:
    with pytest.raises(KeyError):
        await FakeObjectStore({}).fetch("missing")


async def test_fake_mask_redacts_and_counts() -> None:
    masked, count = await FakeMask().mask("call 9876543210 now")
    assert "9876543210" not in masked
    assert count == 1


async def test_fake_mask_redacts_a_grouped_aadhaar() -> None:
    masked, count = await FakeMask().mask("UID 1234 5678 9012 on file")
    assert "1234 5678 9012" not in masked
    assert count == 1


async def test_fake_mask_leaves_ordinary_numbers_alone() -> None:
    masked, count = await FakeMask().mask("clause 3.2 of the 2026 order, 15 units")
    assert masked == "clause 3.2 of the 2026 order, 15 units"
    assert count == 0


async def test_fake_embedder_is_deterministic_and_discriminating() -> None:
    embedder = FakeEmbedder()
    first = await embedder.embed(["a"])
    again = await embedder.embed(["a"])
    other = await embedder.embed(["b"])
    assert first[0] == again[0]
    assert first[0] != other[0]


async def test_fake_embedder_returns_one_embedding_per_text() -> None:
    assert len(await FakeEmbedder().embed(["a", "b", "c"])) == 3


async def test_fake_embedder_produces_both_dense_and_sparse() -> None:
    (embedding,) = await FakeEmbedder().embed(["tariff schedule"])
    assert len(embedding.dense) > 0
    assert len(embedding.sparse) > 0


async def test_fake_job_store_is_idempotent_per_key() -> None:
    store = FakeJobStore()
    first = await store.create(_job("j1"), idempotency_key="k")
    assert await store.find_by_key("k") == first


async def test_fake_job_store_returns_none_for_an_unknown_key() -> None:
    assert await FakeJobStore().find_by_key("nope") is None


async def test_fake_chunk_store_compares_within_one_family() -> None:
    store = FakeChunkStore()
    await store.write(
        collection_id="c", doc_family_id="d", meta=_meta(), chunks=(), content_sha256="abc"
    )

    async def compare(collection: str, family: str, sha256: str = "abc") -> StoredMatch:
        return await store.compare(
            collection_id=collection,
            doc_family_id=family,
            chunks=(),
            content_sha256=sha256,
        )

    assert await compare("c", "d") is StoredMatch.CURRENT
    assert await compare("c", "d", "other text") is StoredMatch.NEW
    assert await compare("other", "d") is StoredMatch.NEW
    assert await compare("c", "other") is StoredMatch.NEW


async def test_claim_pending_returns_each_job_once() -> None:
    store = FakeJobStore()
    await store.create(_job("j1"), idempotency_key="k1")
    claimed = await store.claim_pending()
    assert claimed is not None
    assert claimed.job_id == "j1"
    assert claimed.state is JobState.RUNNING
    assert await store.claim_pending() is None


async def test_quarantined_jobs_are_listed_and_others_are_not() -> None:
    store = FakeJobStore()
    await store.create(_job("good"), idempotency_key="k1")
    await store.create(_job("bad"), idempotency_key="k2")
    await store.update(
        IngestionJob(
            job_id="bad",
            collection_id="c1",
            object_ref="o1",
            doc_family_id=None,
            state=JobState.QUARANTINED,
            failure=FailureRecord(reason=FailureReason.CORRUPT),
        )
    )
    listed = await store.list_quarantined(limit=10)
    assert [job.job_id for job in listed] == ["bad"]


async def test_fake_audit_records_counts_without_text() -> None:
    audit = FakeAudit()
    await audit.record(
        AuditEntry(
            event="ingested",
            collection_id="c1",
            doc_family_id="d1",
            chunk_count=3,
            redaction_count=1,
        )
    )
    assert audit.events[0].chunk_count == 3
    assert audit.events[0].failure is None


def test_an_audit_entry_has_no_field_that_could_carry_text() -> None:
    """I-1: the audit surface is a closed type precisely so content cannot slip in."""
    text_bearing = {"text", "title", "filename", "content", "snippet", "detail"}
    assert not text_bearing & set(AuditEntry.__dataclass_fields__)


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


@pytest.mark.parametrize("sample", SAMPLES_93)
async def test_fake_mask_covers_issue_93_formats(sample: str) -> None:
    masked, count = await FakeMask().mask(f"call {sample} now")
    assert count >= 1
    assert not re.search(r"\d{5,}", masked)


async def test_fake_job_store_reports_a_lost_job_as_no_longer_held() -> None:
    store = FakeJobStore()
    job = IngestionJob(
        job_id="j1", collection_id="c", object_ref="o", doc_family_id="f", state=JobState.RUNNING
    )
    assert await store.still_held(job) is True
    store.lost.add("j1")
    assert await store.still_held(job) is False


async def test_fake_job_store_records_no_outcome_for_a_lost_job() -> None:
    """As the queue does: an outcome from a worker that no longer holds the job changes nothing."""
    store = FakeJobStore()
    assert await store.update(_job()) is True
    store.lost.add("j1")
    assert await store.update(replace(_job(), state=JobState.QUARANTINED)) is False
    assert await store.get("j1") == _job()
