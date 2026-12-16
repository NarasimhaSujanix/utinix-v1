"""The ingestion pipeline.

Stage order:

    fetch -> detect -> route -> extract -> reject-if-empty -> screen
          -> mask -> chunk -> embed -> store -> audit

Two orderings here are deliberate and differ from the design document.

**Masking precedes chunking.** The design chunks first. An Aadhaar or phone number split
across a chunk boundary then matches no pattern in either chunk and reaches the store intact -
a silent breach of I-6, the one invariant with no unmask path to recover through. Masking the
document first also makes chunk spans index into masked text, which answer-time quote
verification needs anyway.

**Screening precedes masking.** Masking removes identifiers, not injection payloads, and
screening early short-circuits the embedding spend on a document that is about to be
quarantined.

Failure classification is the other load-bearing decision. A deterministic fault (corrupt,
encrypted, unparseable, empty, injected) quarantines for human review; a dependency fault
(object store or model server down) fails retryably. Collapsing the two would let one Cortex
outage bury a day of good documents in a queue nobody re-runs.

Control flow: `_pipeline` raises on any failure and the single handler in `ingest_object`
turns that into a typed outcome, so there is exactly one place where a job's state is
persisted and audited. Every path through ingestion is recorded; none can exit silently.
"""

from __future__ import annotations

import hashlib
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace

from utinix.lens.internal.chunks import Chunk, chunk_document
from utinix.lens.internal.detect import detect_type
from utinix.lens.internal.failures import FailureReason, FailureRecord, IngestionError
from utinix.lens.internal.injection import scan_for_injection
from utinix.lens.internal.model import Block, DocumentMeta, MaskedDocument, ParsedDocument
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.lens.ports import (
    AuditEntry,
    AuditPort,
    ChunkStorePort,
    EmbedPort,
    ExtractorPort,
    IngestionJob,
    JobState,
    JobStorePort,
    MaskPort,
    ObjectStorePort,
    StoredChunk,
)

# Errors that mean "a dependency is down", not "this document is bad". Deliberately narrow:
# anything broader would classify a bug in our own code as a retryable outage and spin on it.
_TRANSIENT_ERRORS: tuple[type[Exception], ...] = (ConnectionError, TimeoutError, OSError)

# The object store additionally signals "no such ref" by KeyError. That is transient at fetch
# time (Relay may not have finished writing) but would be a bug anywhere else, so it is only
# tolerated there.
_FETCH_ERRORS: tuple[type[Exception], ...] = (*_TRANSIENT_ERRORS, KeyError)

_SNIFF_BYTES = 512


@dataclass(frozen=True, slots=True)
class IngestionDeps:
    """Everything the pipeline needs, injected by the composition root."""

    objects: ObjectStorePort
    mask: MaskPort
    embedder: EmbedPort
    chunks: ChunkStorePort
    jobs: JobStorePort
    audit: AuditPort
    registry: ExtractorRegistry


@dataclass(frozen=True, slots=True)
class _Outcome:
    """What happened to one document, before it is persisted."""

    state: JobState
    chunk_count: int = 0
    redaction_count: int = 0
    failure: FailureRecord | None = None


class _DependencyDown(Exception):
    """A downstream service was unreachable. Retry the job unchanged."""

    def __init__(self, stage: str) -> None:
        super().__init__(stage)
        self.stage = stage


@contextmanager
def _dependency(
    stage: str, *, errors: tuple[type[Exception], ...] = _TRANSIENT_ERRORS
) -> Generator[None]:
    """Translate transport failures in one stage into a retryable `_DependencyDown`."""
    try:
        yield
    except errors as error:
        raise _DependencyDown(stage) from error


def _family(job: IngestionJob) -> str:
    """The logical document this version belongs to.

    Absent an explicit family, derive a stable one from the source so re-ingesting the same
    path supersedes rather than duplicates.
    """
    return job.doc_family_id or f"auto:{job.collection_id}:{job.filename or job.object_ref}"


def _seed_meta(job: IngestionJob, media_type: str) -> DocumentMeta:
    return DocumentMeta(title=job.filename or job.object_ref, media_type=media_type)


def _extract(
    candidates: tuple[ExtractorPort, ...], payload: bytes, meta: DocumentMeta
) -> ParsedDocument:
    """Try each candidate in order; the last typed failure becomes the document's failure."""
    last: IngestionError | None = None
    for extractor in candidates:
        try:
            return extractor.parse(payload, meta)
        except IngestionError as error:
            last = error
    raise last if last is not None else IngestionError(FailureReason.UNSUPPORTED_TYPE, "no_handler")


async def _mask_document(mask: MaskPort, document: ParsedDocument) -> MaskedDocument:
    """Mask every block, keeping structure intact.

    Per block rather than on the joined text so breadcrumbs and page numbers survive, and
    still before any chunk boundary exists.
    """
    masked_blocks: list[Block] = []
    redactions = 0
    for block in document.blocks:
        masked_text, hits = await mask.mask(block.text)
        redactions += hits
        masked_blocks.append(replace(block, text=masked_text))
    return MaskedDocument(
        meta=document.meta, blocks=tuple(masked_blocks), redaction_count=redactions
    )


async def _embed_and_store(
    deps: IngestionDeps,
    job: IngestionJob,
    document: MaskedDocument,
    chunks: tuple[Chunk, ...],
    content_sha256: str,
) -> None:
    """One batched embedding call for the whole document, then one write."""
    embeddings = await deps.embedder.embed([chunk.text for chunk in chunks])
    stored = tuple(
        StoredChunk(
            ordinal=chunk.ordinal,
            text=chunk.text,
            breadcrumb=chunk.breadcrumb,
            page=chunk.page,
            span=chunk.span,
            embedding=embedding,
        )
        for chunk, embedding in zip(chunks, embeddings, strict=True)
    )
    await deps.chunks.write(
        collection_id=job.collection_id,
        doc_family_id=_family(job),
        meta=document.meta,
        chunks=stored,
        content_sha256=content_sha256,
    )


async def _pipeline(deps: IngestionDeps, job: IngestionJob) -> _Outcome:
    """Run the stages. Raises `IngestionError` or `_DependencyDown` on any failure."""
    with _dependency("object_fetch", errors=_FETCH_ERRORS):
        payload = await deps.objects.fetch(job.object_ref)

    content_sha256 = hashlib.sha256(payload).hexdigest()
    with _dependency("dedup_lookup"):
        already_known = await deps.chunks.has_content(
            collection_id=job.collection_id, content_sha256=content_sha256
        )
    if already_known:
        return _Outcome(state=JobState.SUCCEEDED)

    detected = detect_type(payload[:_SNIFF_BYTES], job.filename)
    candidates = deps.registry.resolve(detected.media_type)
    if not candidates:
        raise IngestionError(FailureReason.UNSUPPORTED_TYPE, detected.media_type.replace("/", "_"))

    document = _extract(candidates, payload, _seed_meta(job, detected.media_type))
    if document.is_empty():
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_extractable_text")

    detector = scan_for_injection(document)
    if detector is not None:
        raise IngestionError(FailureReason.INJECTION_SUSPECTED, detector)

    with _dependency("mask"):
        masked = await _mask_document(deps.mask, document)

    chunks = chunk_document(masked)
    if not chunks:
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_chunks")

    with _dependency("embed_or_store"):
        await _embed_and_store(deps, job, masked, chunks, content_sha256)

    return _Outcome(
        state=JobState.SUCCEEDED,
        chunk_count=len(chunks),
        redaction_count=masked.redaction_count,
    )


async def _finish(deps: IngestionDeps, job: IngestionJob, outcome: _Outcome) -> IngestionJob:
    """Persist the outcome and audit it. The single exit for every path through ingestion."""
    finished = replace(
        job, state=outcome.state, chunk_count=outcome.chunk_count, failure=outcome.failure
    )
    await deps.jobs.update(finished)
    await deps.audit.record(
        AuditEntry(
            event="document_ingested"
            if outcome.state is JobState.SUCCEEDED
            else "document_rejected",
            collection_id=job.collection_id,
            doc_family_id=_family(job),
            chunk_count=outcome.chunk_count,
            redaction_count=outcome.redaction_count,
            failure=outcome.failure,
        )
    )
    return finished


async def ingest_object(deps: IngestionDeps, job: IngestionJob) -> IngestionJob:
    """Run one job to completion. Never raises for a bad document; returns a typed outcome."""
    try:
        outcome = await _pipeline(deps, job)
    except IngestionError as error:
        outcome = _Outcome(state=JobState.QUARANTINED, failure=error.as_record())
    except _DependencyDown as error:
        outcome = _Outcome(
            state=JobState.FAILED,
            failure=FailureRecord(
                reason=FailureReason.DEPENDENCY_UNAVAILABLE,
                detail_code=error.stage,
                retryable=True,
            ),
        )
    return await _finish(deps, job, outcome)


async def run_pending_job(deps: IngestionDeps) -> IngestionJob | None:
    """Claim one pending job and ingest it. Returns None when the queue is empty."""
    job = await deps.jobs.claim_pending()
    if job is None:
        return None
    return await ingest_object(deps, job)
