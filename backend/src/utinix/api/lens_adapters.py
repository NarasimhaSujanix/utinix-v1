"""Adapters that join Lens's ports to Vault and Cortex, for the API and the Lens worker.

Lens owns no I/O (`lens.ports`); Vault and Cortex offer their own ports. These classes translate
between the two and nothing more, so both sides stay testable with their fakes. The real Vault
and Cortex objects are built in `utinix_server` (the module walls keep drivers out of here).

Two processes use this module. The API creates and reads jobs (`build_api_deps`): it never
ingests, so its other ports refuse. The Lens worker (`build_worker_deps`) claims and runs them.

Failures are typed for Lens (#86, Lens part closed). A model outage (unavailable, timeout,
overloaded) becomes a `ConnectionError`, so the pipeline retries it and does not quarantine a
good document. A missing object is terminal, not an outage: the queue row points at an object
that is gone, and waiting will not bring it back (design 7.1).

A document Lens read to the end but will not publish (two readers disagreed on a table's
numbers) goes to `VaultHeldStore`: stored as a draft that search never sees, until a knowledge
owner accepts or rejects it through Vault's `HeldReview` (ADR 0032).

P0 gaps, on purpose:
- Masking is Shield's document view (`ShieldMask`): identifiers masked, names kept.
- The audit record goes to the log, as ids and counts only, until the audit database is wired.
- Titles for citations go to the dev manifest the chat API reads (`ManifestWriter`).
- Embeddings are dense only. Vault stores no sparse vector; the full-text leg covers lexical.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import wraps
from pathlib import Path
from types import CoroutineType
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from utinix.cortex.errors import (
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
)
from utinix.cortex.ports import EmbedderPort, OcrReader, OcrReaderPort
from utinix.lens.api import (
    MAX_ATTEMPTS,
    SCAN_PENDING,
    AttachmentDeps,
    AuditEntry,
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
    MaskBlock,
    ObjectNotReady,
    OcrDeps,
    OcrPage,
    OcrReplyError,
    OcrUnavailable,
    PageImage,
    PageRoute,
    ReadReport,
    StoredChunk,
    StoredMatch,
    WorkerMustStop,
    default_registry,
    document_family,
    parse_paddleocr_lines,
    parse_paddleocr_vl,
)
from utinix.shield import api as shield
from utinix.shield.ports import DocumentBlock
from utinix.vault.ports import (
    MAX_BREADCRUMB_CHARS,
    MAX_BREADCRUMB_DEPTH,
    MAX_HELD_FINDINGS,
    ChunkRepository,
    ClaimLostError,
    DatabaseConfigError,
    HeldFinding,
    HeldVersions,
    IngestionJobRow,
    IngestionQueue,
    JobCompletion,
    JobHold,
    KnowledgeIntake,
    NewChunk,
    NewIngestionJob,
    ObjectStore,
    Reading,
    ReadingConcern,
    ReadingStore,
    ScanPending,
    VersionChangedError,
    validate_new_chunks,
    validate_window,
)

_log = logging.getLogger("utinix.api.lens")


def _stops_worker[**P, R](
    call: Callable[P, CoroutineType[Any, Any, R]],
) -> Callable[P, CoroutineType[Any, Any, R]]:
    """Vault's `DatabaseConfigError` becomes Lens's `WorkerMustStop`: a refused login is the
    worker's configuration, never the document's fault, so no document is quarantined (#442)."""

    @wraps(call)
    async def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await call(*args, **kwargs)
        except DatabaseConfigError as error:
            raise WorkerMustStop(error.kind) from error

    return guarded


IST: Final = ZoneInfo("Asia/Kolkata")

UNTITLED: Final = "Untitled document"
_TITLE_MAX: Final = 300
_DETAIL: Final = re.compile(r"[^A-Za-z0-9_.:-]")
_EXTENSION: Final = re.compile(r"\.([A-Za-z0-9]{1,10})$")
_REASONS: Final = frozenset(r.value for r in FailureReason)
# A quarter of Vault's total, so a root and a leaf always fit together whatever their length.
_SEGMENT_MAX: Final = MAX_BREADCRUMB_CHARS // 4
_CLIPPED: Final = "\u2026"
# Waiting for a virus scan: look again after this, and give up (a typed `scan_timeout`
# failure that counts as an attempt) once the job is older than the limit.
SCAN_RECHECK: Final = timedelta(seconds=5)
SCAN_WAIT_LIMIT: Final = timedelta(minutes=30)


class UnknownCollection(LookupError):
    """The request names a collection this organisation does not have (or that is archived)."""


class UnknownObject(LookupError):
    """The request's `object_ref` is not a stored object id."""


def _detail(code: str) -> str | None:
    """A failure detail the queue's column accepts: a short code, never a message."""
    cleaned = _DETAIL.sub("_", code)[:64]
    return cleaned or None


def fit_breadcrumb(breadcrumb: Sequence[str]) -> tuple[str, ...]:
    """A breadcrumb Vault accepts: no NUL, at most 16 segments and 500 characters in all.

    Extractors do not bound headings (a long bold paragraph can read as one, numbering can nest
    deep), and Vault refusing the breadcrumb would quarantine the whole document. So each
    segment is clipped to `_SEGMENT_MAX` with an ellipsis, and while the path is still too deep
    or too long the segment just below the root is dropped. The root (which part of the
    document) and the leaf with its nearest ancestors (the clause a citation names) survive;
    the middle of the path is the least informative. This runs on masked text: a clip can cut
    a mask token short but never reveals what it replaced (I-6).
    """
    segments = [_clip(segment.replace("\x00", "")) for segment in breadcrumb]
    segments = [segment for segment in segments if segment]
    while len(segments) > 2 and (
        len(segments) > MAX_BREADCRUMB_DEPTH
        or sum(len(segment) for segment in segments) > MAX_BREADCRUMB_CHARS
    ):
        del segments[1]
    return tuple(segments)


def _clip(segment: str) -> str:
    if len(segment) <= _SEGMENT_MAX:
        return segment
    return segment[: _SEGMENT_MAX - len(_CLIPPED)].rstrip() + _CLIPPED


def file_extension(filename: str | None) -> str | None:
    if not filename:
        return None
    found = _EXTENSION.search(filename)
    return found.group(1).lower() if found else None


def _failure(row: IngestionJobRow) -> FailureRecord | None:
    if row.error_code is None:
        return None
    if row.error_code in _REASONS:
        reason = FailureReason(row.error_code)
        detail = row.failure_detail or ""
    else:  # the reaper's `worker_lost`: the worker died, which is a dependency going away
        reason, detail = FailureReason.DEPENDENCY_UNAVAILABLE, row.error_code
    retryable = row.status == "queued" if row.failure_retryable is None else row.failure_retryable
    # A held job's failure names the pages of its doubtful tables, as the pipeline reported it.
    pages = tuple(sorted({finding.page for finding in row.findings}))
    return FailureRecord(reason=reason, detail_code=detail, retryable=retryable, pages=pages)


def _state(row: IngestionJobRow) -> JobState:
    match row.status:
        case "queued":
            return JobState.FAILED if row.error_code is not None else JobState.PENDING
        case "running":
            return JobState.RUNNING
        case "done":
            return JobState.SUCCEEDED
        case "held":
            return JobState.HELD
        case "quarantined" | "failed" | "rejected":
            # `failed` is the queue giving up (retries exhausted or the reaper): Lens's name for
            # "terminal, waiting for a human" is QUARANTINED. `rejected` is a held document an
            # owner refused: terminal with its `low_quality` reason, and Lens has no closer
            # state. The queue keeps the two apart, so it is not in the quarantine list.
            return JobState.QUARANTINED


def to_job(row: IngestionJobRow) -> IngestionJob:
    """A queue row as Lens sees it. The filename is not stored: only a type hint survives."""
    return IngestionJob(
        job_id=str(row.id),
        collection_id="" if row.collection_id is None else str(row.collection_id),
        object_ref=str(row.object_id),
        doc_family_id=row.doc_family_id,
        state=_state(row),
        chunk_count=row.chunk_count or 0,
        failure=_failure(row),
        filename=None if row.source_ext is None else f"upload.{row.source_ext}",
        effective_from=row.effective_from,
        effective_to=row.effective_to,
        request_fingerprint=row.request_fingerprint,
        attempts=row.attempts,
        replaces_version=None if row.replaces_version is None else str(row.replaces_version),
    )


@dataclass
class Publications:
    """What the chunk store published per (collection, family), until the job store reports it.

    Lens writes chunks and then reports the job done through two different ports; the version
    id the job row records travels between them here, keyed by what both calls know.
    """

    _claimed: dict[tuple[str, str], UUID] = field(default_factory=lambda: {})
    _files: dict[tuple[str, str], UUID] = field(default_factory=lambda: {})
    _published: dict[tuple[str, str], tuple[UUID, UUID, bool]] = field(default_factory=lambda: {})

    def claim(
        self, collection_id: str, family: str, job_id: UUID, object_id: UUID | None = None
    ) -> None:
        """The job a worker holds for this family, so the chunk store can complete it, and the
        stored file it reads, whose masked name is the title of a document without a heading."""
        self._claimed[collection_id, family] = job_id
        if object_id is not None:
            self._files[collection_id, family] = object_id

    def file_of(self, collection_id: str, family: str) -> UUID | None:
        return self._files.get((collection_id, family))

    def claimed(self, collection_id: str, family: str) -> UUID | None:
        return self._claimed.get((collection_id, family))

    def release(self, collection_id: str, family: str) -> None:
        """Forget a claim that ended without a report (the claim was lost)."""
        self._claimed.pop((collection_id, family), None)
        self._files.pop((collection_id, family), None)

    def completed(self, collection_id: str, family: str) -> bool:
        """The publish already finished the job, so a gone claim is no loss."""
        published = self._published.get((collection_id, family))
        return published is not None and published[2]

    def record(
        self,
        collection_id: str,
        family: str,
        document_id: UUID,
        version: UUID,
        *,
        completed: bool = False,
    ) -> None:
        self._published[collection_id, family] = (document_id, version, completed)

    def take(self, collection_id: str, family: str) -> tuple[UUID | None, UUID | None, bool]:
        self._claimed.pop((collection_id, family), None)
        self._files.pop((collection_id, family), None)
        return self._published.pop((collection_id, family), (None, None, False))


class UnclaimedWrite(RuntimeError):
    """A chunk write for a job this worker never claimed: a wiring bug, never a document fault."""

    def __init__(self) -> None:
        super().__init__("chunk write without a claimed job")


class VaultJobStore:
    """`JobStorePort` over Vault's ingestion queue.

    In the worker, a claimed job is heartbeated until Lens reports its outcome, so a long
    document is not reaped and handed to a second worker while the first still runs it.
    """

    def __init__(
        self,
        queue: IngestionQueue,
        intake: KnowledgeIntake,
        *,
        worker: str = "api",
        publications: Publications | None = None,
        heartbeat_seconds: float = 30.0,
    ) -> None:
        self._queue = queue
        self._intake = intake
        self._worker = worker
        self._publications = publications or Publications()
        self._heartbeat_seconds = heartbeat_seconds
        self._beats: dict[str, asyncio.Task[None]] = {}
        self._lost: set[str] = set()
        self._keys: dict[str, tuple[str, str]] = {}  # job id -> (collection, family)

    async def create(self, job: IngestionJob, *, idempotency_key: str) -> IngestionJob:
        collection = await self._intake.collection(job.collection_id)
        if collection is None:
            raise UnknownCollection(job.collection_id)
        try:
            object_id = UUID(job.object_ref)
        except ValueError:
            raise UnknownObject(job.object_ref) from None
        if not await self._intake.object_exists(object_id):
            raise UnknownObject(job.object_ref)  # not ours, deleted or blocked: 422, not a 500
        # The family is fixed here, against the collection's id: a request naming the collection
        # and one using its id must supersede the same document, and the worker never sees the
        # filename the automatic family is derived from.
        resolved = replace(job, collection_id=str(collection.id))
        row = await self._queue.create(
            NewIngestionJob(
                collection_id=collection.id,
                object_id=object_id,
                idempotency_key=idempotency_key,
                request_fingerprint=job.request_fingerprint or "",
                doc_family_id=document_family(resolved),
                source_ext=file_extension(job.filename),
                effective_from=job.effective_from,
                effective_to=job.effective_to,
                # Lens quarantines on the claim *after* MAX_ATTEMPTS retryable failures, so the
                # queue must allow that one more claim before it gives up on its own.
                max_attempts=MAX_ATTEMPTS + 1,
            )
        )
        return to_job(row)

    async def get(self, job_id: str) -> IngestionJob | None:
        try:
            parsed = UUID(job_id)
        except ValueError:
            return None
        row = await self._queue.get(parsed)
        return None if row is None else to_job(row)

    async def find_by_key(self, idempotency_key: str) -> IngestionJob | None:
        row = await self._queue.find_by_key(idempotency_key)
        return None if row is None else to_job(row)

    @_stops_worker
    async def claim_pending(self) -> IngestionJob | None:
        row = await self._queue.claim(self._worker)
        if row is None:
            return None
        job = to_job(row)
        # The collection's personal-data rule, read at claim time so a change applies to every
        # job not yet read (AD-KN-02). A collection archived meanwhile holds nothing: the
        # chunk store refuses its write anyway.
        collection = await self._intake.collection(job.collection_id) if job.collection_id else None
        if collection is not None and collection.hold_personal_data:
            job = replace(job, hold_personal_data=True)
        self._lost.discard(job.job_id)
        self._keys[job.job_id] = (job.collection_id, document_family(job))
        self._publications.claim(*self._keys[job.job_id], row.id, row.object_id)
        self._beats[job.job_id] = asyncio.create_task(self._beat(row.id))
        return job

    async def _beat(self, job_id: UUID) -> None:
        failures = 0
        delay = self._heartbeat_seconds
        while True:
            await asyncio.sleep(delay)
            try:
                held = await self._queue.heartbeat(job_id, self._worker)
            except (ConnectionError, TimeoutError, OSError) as error:
                # One database blip must not end heartbeating for the rest of the job, or the
                # reaper hands a healthy job to a second worker. Retry with capped backoff.
                failures += 1
                _log.warning("lens.job.heartbeat_retry", extra={"error.type": type(error).__name__})
                delay = min(self._heartbeat_seconds, 2**failures) + random.uniform(0, 1)  # noqa: S311 - jitter, not security
                continue
            failures = 0
            delay = self._heartbeat_seconds
            if not held:
                key = str(job_id)
                if self._beats.get(key) is asyncio.current_task():
                    del self._beats[key]  # nothing left to stop; a re-claim starts clean
                if self._done(key):
                    return  # our publish finished the job: the claim ended, it was not lost
                _log.warning("lens.job.claim_lost")
                self._lost.add(key)
                return

    def _done(self, job_id: str) -> bool:
        key = self._keys.get(job_id)
        return key is not None and self._publications.completed(*key)

    async def still_held(self, job: IngestionJob) -> bool:
        if self._done(job.job_id):
            return True
        held = job.job_id not in self._lost and await self._queue.heartbeat(
            UUID(job.job_id), self._worker
        )
        if not held:
            # The claim is gone and no outcome will be reported, so `update` never stops the
            # beat; stop it here, and forget the loss so a later re-claim starts clean.
            await self._stop_beat(job.job_id)
            self._lost.discard(job.job_id)
        return held

    async def _stop_beat(self, job_id: str) -> None:
        key = self._keys.pop(job_id, None)
        if key is not None:
            self._publications.release(*key)
        task = self._beats.pop(job_id, None)
        if task is None:
            return
        task.cancel()
        await asyncio.wait([task])
        if not task.cancelled() and (error := task.exception()) is not None:
            # A heartbeat that failed only risks a reap; the outcome is still reported below.
            _log.warning("lens.job.heartbeat_failed", extra={"error.type": type(error).__name__})

    @_stops_worker
    async def update(self, job: IngestionJob) -> bool:
        await self._stop_beat(job.job_id)
        self._lost.discard(job.job_id)
        job_id = UUID(job.job_id)
        failure = job.failure
        document_id, version, completed = self._publications.take(
            job.collection_id, document_family(job)
        )
        if job.state is JobState.HELD:
            # The hold set the job `held` in the transaction that wrote its draft. Without
            # that there is no draft to decide on, so nothing here may mark the job held.
            held = completed
        elif job.state is JobState.SUCCEEDED:
            # A publish finished the job in its own transaction; only the dedup path, which
            # wrote nothing, still has a job to complete here.
            held = completed or await self._queue.complete(
                job_id,
                self._worker,
                chunk_count=job.chunk_count,
                document_id=document_id,
                version_id=version,
            )
        elif (
            job.state is JobState.FAILED
            and failure is not None
            and failure.detail_code == SCAN_PENDING
        ):
            # Waiting for the virus scan is not a failed attempt: back in the queue after a
            # delay, until the wait limit makes it a typed `scan_timeout` failure.
            held = (
                await self._queue.defer(
                    job_id,
                    self._worker,
                    delay=SCAN_RECHECK,
                    wait_limit=SCAN_WAIT_LIMIT,
                    error_code=failure.reason.value,
                    detail=SCAN_PENDING,
                )
                is not None
            )
        elif job.state is JobState.FAILED and failure is not None:
            held = (
                await self._queue.fail(
                    job_id,
                    self._worker,
                    error_code=failure.reason.value,
                    detail=_detail(failure.detail_code),
                )
                is not None
            )
        elif job.state is JobState.QUARANTINED and failure is not None:
            held = await self._queue.quarantine(
                job_id,
                self._worker,
                error_code=failure.reason.value,
                detail=_detail(failure.detail_code),
            )
        else:
            raise ValueError(f"Lens reported no outcome for a job ({job.state})")
        if not held:
            _log.warning("lens.job.not_held", extra={"utinix.outcome": job.state.value})
        return held

    async def list_quarantined(self, *, limit: int) -> tuple[IngestionJob, ...]:
        return tuple(to_job(row) for row in await self._queue.quarantined(limit))


ManifestHook = Callable[[UUID, UUID, str], None]


@dataclass(frozen=True, slots=True)
class _Version:
    """One document ready to be written: its family's document, period and chunks."""

    document_id: UUID
    title: str
    start: datetime
    end: datetime | None
    chunks: list[NewChunk]
    job_id: UUID


def _new_chunks(chunks: Sequence[StoredChunk], audience: frozenset[str]) -> list[NewChunk]:
    """Chunks as Vault stores them: to write, or to compare with the ones it has."""
    return [
        NewChunk(
            content=chunk.text,
            embedding=chunk.embedding.dense,
            audience=audience,
            page_start=chunk.page,
            page_end=chunk.page,  # one page; a held heading can reach the next
            breadcrumb=fit_breadcrumb(chunk.breadcrumb),
            bboxes=tuple((b.page, b.x0, b.y0, b.x1, b.y1) for b in chunk.boxes),
        )
        for chunk in chunks
    ]


def _poorer_copy(stored: Sequence[NewChunk], new: Sequence[NewChunk]) -> bool:
    """Whether the stored passages have pages, boxes or headings and the new ones have none."""
    kinds = ("page_start", "bboxes", "breadcrumb")
    return any(
        any(getattr(c, kind) for c in stored) and not any(getattr(c, kind) for c in new)
        for kind in kinds
    )


class _FamilyWriter:
    """What publishing a document and holding one share: one family is one document, each
    write a new version, for the job this worker claimed.

    Who may read the chunks is the collection's `default_audience` (I-5): retrieval filters on
    it in SQL, so nothing about access is left to the caller or the model.
    """

    def __init__(  # noqa: PLR0913 - the ports it joins, keyword-only past the second
        self,
        intake: KnowledgeIntake,
        org_id: UUID,
        *,
        publications: Publications,
        worker: str,
        on_published: ManifestHook | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._intake = intake
        self._org = org_id
        self._publications = publications
        self._worker = worker
        self._on_published = on_published
        self._clock = clock

    def _start(self, effective_from: date | None) -> datetime:
        """When the published version becomes the one in force (#79).

        A bare ``effective_from`` date names the day the rule takes effect in Asia/Kolkata,
        not UTC: 1 April means 00:00 IST on 1 April, not 00:00 UTC (which is 05:30 IST). An
        unset date falls back to ``now``: the write happens at that moment.
        """
        if effective_from is None:
            return self._clock()
        return datetime.combine(effective_from, time.min, tzinfo=IST)

    def _end(self, effective_to: date | None) -> datetime | None:
        """When the version stops being in force: 00:00 IST on the day after ``effective_to``.

        ``effective_to`` is the last day in force, inclusive, so a chunk is still retrievable at
        23:59 IST on that day and gone at 00:00 IST the next.
        """
        if effective_to is None:
            return None
        return datetime.combine(effective_to + timedelta(days=1), time.min, tzinfo=IST)

    async def _prepare(
        self,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        *,
        retitle: bool = True,
    ) -> _Version:
        collection = await self._intake.collection(collection_id)
        if collection is None:
            raise UnknownCollection(collection_id)
        title = (meta.title.strip() or await self._file_title(collection_id, doc_family_id))[
            :_TITLE_MAX
        ]
        document_id = await self._intake.family_document(
            collection.id, doc_family_id, title if retitle else None
        )
        start = self._start(meta.effective_from)
        end = self._end(meta.effective_to)
        if end is not None and end <= start:
            # Not a back-dated version (below): the document is already out of force.
            raise IngestionError(FailureReason.CORRUPT, "expired_before_start")
        new_chunks = _new_chunks(chunks, collection.audience)
        # Vault's own input check, run here so its ValueError (an empty audience, no chunks)
        # reaches the pipeline as it is and is not read as a back-dated version by the caller.
        validate_new_chunks(new_chunks, start)
        validate_window(start, end)
        job_id = self._publications.claimed(collection_id, doc_family_id)
        if job_id is None:
            raise UnclaimedWrite  # the pipeline only writes for a job this worker claimed
        return _Version(document_id, title, start, end, new_chunks, job_id)

    async def _file_title(self, collection_id: str, doc_family_id: str) -> str:
        """A document with no heading of its own (a scan, a PDF without one) is named after its
        file, as uploaded and masked then (I-6), without the extension; else "Untitled document".
        The raw file name never reaches here: only the masked one Vault stored."""
        object_id = self._publications.file_of(collection_id, doc_family_id)
        name = None if object_id is None else await self._intake.file_name(object_id)
        stem = _EXTENSION.sub("", " ".join((name or "").split())).strip()
        return stem or UNTITLED

    def _written(
        self, collection_id: str, doc_family_id: str, written: _Version, version: UUID
    ) -> None:
        """Tell the job store the write finished the job, and record the title for citations."""
        self._publications.record(
            collection_id, doc_family_id, written.document_id, version, completed=True
        )
        if self._on_published is not None:
            self._on_published(version, written.document_id, written.title)


class VaultChunkStore(_FamilyWriter):
    """`ChunkStorePort` over Vault: one family is one document, each write a new version."""

    def __init__(  # noqa: PLR0913 - the ports it joins, keyword-only past the third
        self,
        chunks: ChunkRepository,
        intake: KnowledgeIntake,
        org_id: UUID,
        *,
        publications: Publications,
        worker: str,
        on_published: ManifestHook | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        super().__init__(
            intake,
            org_id,
            publications=publications,
            worker=worker,
            on_published=on_published,
            clock=clock,
        )
        self._chunks = chunks

    @_stops_worker
    async def write(
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
    ) -> None:
        ready = await self._prepare(collection_id, doc_family_id, meta, chunks)
        complete = JobCompletion(ready.job_id, self._worker, len(ready.chunks))
        try:
            version = await self._chunks.publish_version(
                self._org,
                ready.document_id,
                ready.chunks,
                ready.start,
                sha256=content_sha256,
                effective_to=ready.end,
                complete=complete,
            )
        except ClaimLostError as error:
            raise ClaimLost from error
        except ValueError as error:
            # Vault refuses an effective_from that is not after the current version's start.
            # Retrying cannot change that, so it is a typed bad document, not an outage.
            raise IngestionError(FailureReason.CORRUPT, "backdated_version") from error
        self._written(collection_id, doc_family_id, ready, version)

    @_stops_worker
    async def compare(
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        version: str | None = None,
    ) -> StoredMatch:
        collection = await self._intake.collection(collection_id)
        if collection is None:
            raise UnknownCollection(collection_id)
        found = await self._intake.version_with_content(
            collection.id, doc_family_id, content_sha256
        )
        target = found if version is None else UUID(version)
        if target is None:
            return StoredMatch.NEW
        stored = await self._intake.stored_chunks(target)
        new = _new_chunks(chunks, collection.audience)
        if stored == new or _poorer_copy(stored, new):
            return StoredMatch.CURRENT
        return StoredMatch.OUTDATED if found == target else StoredMatch.NEW

    @_stops_worker
    async def is_published(self, *, collection_id: str, doc_family_id: str) -> bool:
        collection = await self._intake.collection(collection_id)
        if collection is None:
            raise UnknownCollection(collection_id)
        found = await self._intake.version_with_content(collection.id, doc_family_id, None)
        return found is not None

    @_stops_worker
    async def refresh(  # noqa: PLR0913 - one document's write, every argument a keyword
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        version: str | None = None,
    ) -> None:
        reread = version is not None
        target = (
            UUID(version)
            if version is not None
            else await self._intake.version_with_content(
                UUID(collection_id), doc_family_id, content_sha256
            )
        )
        if target is None:
            raise ConnectionError("no version holds this text any more")
        undated = replace(meta, effective_from=None, effective_to=None)  # the period is kept
        # A re-read may find its version ended: the title changes with the passages or not at all.
        ready = await self._prepare(
            collection_id, doc_family_id, undated, chunks, retitle=not reread
        )
        complete = JobCompletion(ready.job_id, self._worker, len(ready.chunks))
        try:
            await self._chunks.replace_chunks(
                self._org,
                target,
                ready.chunks,
                sha256=content_sha256,
                complete=complete,
                reread=reread,
                title=ready.title if reread else None,
            )
        except ClaimLostError as error:
            raise ClaimLost from error
        except VersionChangedError as error:
            if reread:  # ended while the file was read: there is nothing left to replace
                raise IngestionError(FailureReason.CORRUPT, "version_ended") from error
            raise ConnectionError("no version holds this text any more") from error
        self._written(collection_id, doc_family_id, ready, target)


def _unit(value: float) -> float:
    """A page fraction Vault accepts: within 0..1, whatever a reader's geometry made of it."""
    return min(1.0, max(0.0, value)) if value == value else 0.0  # noqa: PLR0124 - NaN is not itself


def held_finding(table: HeldTable) -> HeldFinding:
    """A held table as Vault stores it: its place and counts, with the box inside the page."""
    left, top, right, bottom = (_unit(value) for value in table.bbox)
    return HeldFinding(
        page=table.page,
        bbox=(min(left, right), min(top, bottom), max(left, right), max(top, bottom)),
        numbers=max(0, table.numbers),
        missing=max(0, table.missing),
        extra=max(0, table.extra),
        substitutions=max(0, table.substitutions),
        unfinished=table.unfinished,
    )


class VaultHeldStore(_FamilyWriter):
    """`HeldStorePort` over Vault: the same write as `VaultChunkStore`, as a draft.

    The version, its chunks and the job's `held` state are one transaction in Vault, under the
    same claim check as a publish, so a worker whose claim was reaped leaves nothing behind.
    The draft is invisible to retrieval and to `compare` until an owner accepts it.

    The title goes to the citation manifest now, keyed by the draft's version id: accepting
    happens in the API, which has no title, and a version without one is never cited. Until
    the draft is accepted nothing retrieves that version, so the entry is not read.
    """

    def __init__(  # noqa: PLR0913 - the ports it joins, keyword-only past the third
        self,
        held: HeldVersions,
        intake: KnowledgeIntake,
        org_id: UUID,
        *,
        publications: Publications,
        worker: str,
        on_published: ManifestHook | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        super().__init__(
            intake,
            org_id,
            publications=publications,
            worker=worker,
            on_published=on_published,
            clock=clock,
        )
        self._held = held

    @_stops_worker
    async def write_held(  # noqa: PLR0913 - mirrors the port
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        findings: Sequence[HeldTable],
        personal_data: bool = False,
    ) -> None:
        pages = tuple(sorted({table.page for table in findings}))
        # A hold for the collection's personal-data review has no findings by design.
        for_findings = bool(findings) or not personal_data
        if for_findings and not 1 <= len(findings) <= MAX_HELD_FINDINGS:
            # More doubtful tables than an owner can review (or none, a wiring fault): the
            # document is refused, as every digit mismatch was before there was a held state.
            raise IngestionError(FailureReason.LOW_QUALITY, "digit_mismatch", pages=pages)
        ready = await self._prepare(collection_id, doc_family_id, meta, chunks)
        hold = JobHold(
            ready.job_id,
            self._worker,
            len(ready.chunks),
            tuple(held_finding(table) for table in findings),
            personal_data=not for_findings,
        )
        try:
            version = await self._held.hold_version(
                self._org,
                ready.document_id,
                ready.chunks,
                ready.start,
                hold=hold,
                sha256=content_sha256,
                effective_to=ready.end,
            )
        except ClaimLostError as error:
            raise ClaimLost from error
        except ValueError as error:
            # As for a publish: the version in force starts no earlier than this one would,
            # so it could never be accepted. A typed bad document, not an outage.
            raise IngestionError(FailureReason.CORRUPT, "backdated_version") from error
        self._written(collection_id, doc_family_id, ready, version)


@dataclass(frozen=True, slots=True)
class CortexDocumentEmbedder:
    """`EmbedPort` over Cortex: one batched call per document, as Lens asks."""

    embedder: EmbedderPort

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        try:
            vectors = await self.embedder.embed(list(texts), kind="document")
        except (ModelUnavailable, ModelTimeout, ModelOverloaded) as error:
            # An outage is retried by the pipeline; the message never carries document text (I-1).
            raise ConnectionError("embedding model unavailable") from error
        return tuple(Embedding(dense=tuple(v), sparse={}) for v in vectors)


@dataclass(frozen=True, slots=True)
class CortexOcr:
    """`OcrPort` over Cortex's OCR readers.

    An outage becomes `OcrUnavailable`, which the pipeline retries. A page the reader answered
    for and could not read, or a reply that makes no sense, is `OcrReplyError`: that route
    failing on that page, so the ladder tries the other. `language_hints` stay in Lens (its
    script check uses them); neither reader takes any.
    """

    reader: OcrReaderPort
    routes: frozenset[PageRoute] = frozenset({PageRoute.OCR_LITE, PageRoute.OCR_VLM})

    async def read_page(
        self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
    ) -> OcrPage:
        del language_hints
        if route not in self.routes:
            raise OcrUnavailable(route.value)
        name: OcrReader = "ocr" if route is PageRoute.OCR_VLM else "ocr_lite"
        try:
            reply = await self.reader.read(image.data, reader=name, media_type=image.media_type)
        except (ModelUnavailable, ModelTimeout, ModelOverloaded) as error:
            raise OcrUnavailable(name) from error
        except InvalidModelOutput:
            raise OcrReplyError("ocr_reader_failed") from None
        if route is PageRoute.OCR_VLM:
            return parse_paddleocr_vl(reply, page=image.page)
        return parse_paddleocr_lines(reply, page=image.page, width=image.width, height=image.height)


class ShieldMask:
    """Lens's ``MaskPort`` on Shield's document view (CH-33, I-6).

    Identifiers are masked before anything is chunked, embedded or stored, and there is no
    unmask. Names, addresses and emails in a published document are kept: they are its content.
    """

    async def mask(self, text: str) -> tuple[str, int]:
        report = shield.mask_document(text)
        return report.text.value, report.total

    async def mask_blocks(self, blocks: Sequence[MaskBlock]) -> tuple[tuple[MaskBlock, ...], int]:
        report = shield.mask_document_blocks(
            [DocumentBlock(block.text, block.path) for block in blocks]
        )
        return tuple(MaskBlock(m.text, m.path) for m in report.blocks), report.total


@dataclass(frozen=True, slots=True)
class VaultObjects:
    """`ObjectStorePort` over Vault's object store.

    Faults are typed so the pipeline can tell a bad object from an outage: missing, blocked by
    the scanner (a `PermissionError`, which is an `OSError`: caught first so it never retries)
    and checksum mismatch are terminal `CORRUPT`. A `ConnectionError` passes through to retry.
    """

    store: ObjectStore

    @_stops_worker
    async def fetch(self, object_ref: str) -> bytes:
        try:
            return await self.store.get(UUID(object_ref))
        except ScanPending as error:  # a ConnectionError, so it must come before any retry
            raise ObjectNotReady from error
        except PermissionError as error:
            # The scan worker blocked the object. That is a verdict about malware, not about
            # a damaged file, and it is what the person who uploaded it needs to be told.
            raise IngestionError(FailureReason.MALWARE_FOUND, "object_blocked") from error
        except LookupError as error:
            raise IngestionError(FailureReason.CORRUPT, "object_missing") from error
        except ValueError as error:
            raise IngestionError(FailureReason.CORRUPT, "object_checksum") from error


# Constant event names (I-1); anything Lens reports that is not listed is a refusal.
_AUDIT_LOG_EVENTS: Final = {
    "document_ingested": "lens.document_ingested",
    "document_refreshed": "lens.document_refreshed",
    "document_held": "lens.document_held",
}


class LoggedAudit:
    """`AuditPort` for P0: the outcome to the log until the audit database is wired.

    Pulse lets only constant event names and allowlisted fields out (I-1): the outcome, the
    chunk count and the failure reason survive; ids do not, and the job row keeps those.
    """

    async def record(self, entry: AuditEntry) -> None:
        _log.info(
            _AUDIT_LOG_EVENTS.get(entry.event, "lens.document_rejected"),
            extra={
                "utinix.outcome": entry.event,
                "utinix.items": entry.chunk_count,
                "error.type": None if entry.failure is None else entry.failure.reason.value,
            },
        )


@dataclass(frozen=True, slots=True)
class ManifestWriter:
    """Dev only: adds a published version to the manifest `ManifestSources` reads for titles.

    Written whole to a temporary file and renamed, so the API never reads half a manifest.
    """

    path: Path

    def __call__(self, version: UUID, document_id: UUID, title: str) -> None:
        try:
            manifest: dict[str, object] = json.loads(self.path.read_bytes())
        except FileNotFoundError:
            manifest = {}
        manifest[str(version)] = {"document_id": str(document_id), "title": title}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_name(f".{self.path.name}.{os.getpid()}")
        partial.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
        partial.replace(self.path)


class _NotInTheApi:
    """The API process only queues jobs. A call here means a wiring mistake, so it fails."""

    @staticmethod
    def _refuse() -> RuntimeError:
        return RuntimeError("the API does not ingest; the Lens worker does")

    async def fetch(self, object_ref: str) -> bytes:
        raise self._refuse()

    async def mask(self, text: str) -> tuple[str, int]:
        raise self._refuse()

    async def mask_blocks(self, blocks: Sequence[MaskBlock]) -> tuple[tuple[MaskBlock, ...], int]:
        raise self._refuse()

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        raise self._refuse()

    async def write(
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
    ) -> None:
        raise self._refuse()

    async def compare(self, **document: object) -> StoredMatch:
        raise self._refuse()

    async def is_published(self, *, collection_id: str, doc_family_id: str) -> bool:
        raise self._refuse()

    async def refresh(self, **document: object) -> None:
        raise self._refuse()

    async def record(self, entry: AuditEntry) -> None:
        raise self._refuse()


def build_api_deps(queue: IngestionQueue, intake: KnowledgeIntake) -> IngestionDeps:
    """The API's ingestion routes: real jobs, nothing else (the worker ingests)."""
    refuse = _NotInTheApi()
    return IngestionDeps(
        objects=refuse,
        mask=refuse,
        embedder=refuse,
        chunks=refuse,
        jobs=VaultJobStore(queue, intake),
        audit=refuse,
        registry=default_registry(),
    )


class VaultReadReports:
    """`ReadReportPort` over Vault: how well each job's file was read, for its owner."""

    def __init__(self, store: ReadingStore) -> None:
        self._store = store

    async def save(self, job_id: str, report: ReadReport) -> None:
        await self._store.save(
            UUID(job_id),
            Reading(
                kind=report.kind.value,
                pages=report.pages,
                parts=report.parts,
                clean=report.clean,
                tables=report.tables,
                tables_clean=report.tables_clean,
                scripts=report.scripts,
                concerns=tuple(ReadingConcern(c.page, c.problem.value) for c in report.concerns),
            ),
        )


def build_attachment_deps(
    *, embedder: EmbedderPort, registry: ExtractorRegistry, ocr: OcrDeps | None = None
) -> AttachmentDeps:
    """What `lens.api.read_attachment` needs, for the worker that ingests chat attachments: the
    same masker, embedder, parsers and OCR as the Knowledge lane. `registry` has no default,
    because a user's file must go to the sandboxed parsers (``parser_registry``)."""
    return AttachmentDeps(
        mask=ShieldMask(),
        embedder=CortexDocumentEmbedder(embedder),
        registry=registry,
        ocr=ocr,
    )


def build_worker_deps(  # noqa: PLR0913 - keyword-only; one per port the worker needs
    *,
    org_id: UUID,
    worker: str,
    queue: IngestionQueue,
    intake: KnowledgeIntake,
    chunks: ChunkRepository,
    objects: ObjectStore,
    embedder: EmbedderPort,
    manifest: Path | None = None,
    registry: ExtractorRegistry | None = None,
    ocr: OcrDeps | None = None,
    held: HeldVersions | None = None,
    readings: ReadingStore | None = None,
) -> IngestionDeps:
    """The Lens worker, with every port real. `registry` is the worker's parsers, sandboxed
    ones included (``utinix_server.parser_registry``); the default is the in-process set. `ocr`
    None leaves OCR off: a scan is refused as needing it. `held` is where a document whose
    table numbers are in doubt waits for an owner; None refuses such a document, as before.
    `readings` keeps how well each file was read; None keeps nothing."""
    publications = Publications()
    on_published = None if manifest is None else ManifestWriter(manifest)
    held_store = (
        None
        if held is None
        else VaultHeldStore(
            held,
            intake,
            org_id,
            publications=publications,
            worker=worker,
            on_published=on_published,
        )
    )
    return IngestionDeps(
        objects=VaultObjects(objects),
        mask=ShieldMask(),
        embedder=CortexDocumentEmbedder(embedder),
        chunks=VaultChunkStore(
            chunks,
            intake,
            org_id,
            publications=publications,
            worker=worker,
            on_published=on_published,
        ),
        jobs=VaultJobStore(queue, intake, worker=worker, publications=publications),
        audit=LoggedAudit(),
        registry=registry if registry is not None else default_registry(),
        ocr=ocr,
        held_store=held_store,
        reports=None if readings is None else VaultReadReports(readings),
    )
