"""The ingestion pipeline.

Stage order:

    fetch -> detect -> route -> extract -> text-layer check -> normalize -> reject-if-empty
          -> dates -> screen -> mask -> chunk -> dedup -> embed -> claim check -> store -> audit

Four orderings here are deliberate and differ from the design document.

**Masking precedes chunking.** The design chunks first. An Aadhaar or phone number split
across a chunk boundary then matches no pattern in either chunk and reaches the store intact -
a silent breach of I-6, the one invariant with no unmask path to recover through. Masking the
document first also makes chunk spans index into masked text, which answer-time quote
verification needs anyway.

**Masking spans block boundaries, not just chunk boundaries.** `<p>`, `<br>`, `<td>` and `<li>`
are all block tags, so a page rendering as `Aadhaar 1234 5678 9012` arrives as three blocks and
a per-block masker never sees the number. `_mask_document` hands every block to the masker at
once, which reads them as one text and redacts the part of a match each block holds. Every
block keeps its kind, level, page and breadcrumb depth, so a split identifier costs nothing in
citation quality.

**Breadcrumbs and the title are masked too.** Both are built from document content and both
are persisted beside the chunk; the breadcrumb is rendered with every citation, so an
unmasked one is not merely leakage at rest but something a user is shown.

**Screening precedes masking.** Masking removes identifiers, not injection payloads, and
screening early short-circuits the embedding spend on a document about to be quarantined.

**Dedup follows masking, and is keyed on the masked text.** A hash of the original stored
beside the masked text is a confirmation oracle: for a one-row CSV, anyone with read access
can enumerate candidate identifiers, rebuild the document and compare. Hashing after masking
costs one extraction on a duplicate and removes the oracle. The key is also scoped to the
document family, because a key scoped only to content meant the same bytes filed under a
second family reported SUCCEEDED while nothing was stored for that family.

**The request's dates win; text dates only fill gaps.** The ingestion request is the system of
record for version metadata, so dates found in the document ("with effect from ...") are used
only where the request has none. Two different dates on one side are ambiguous and set nothing.
An end date read from the text that is already past at ingest (in IST) quarantines the document
as `corrupt` / `expired_in_text`, whether or not a start date was found: publishing it would
either fail later on an empty window or file a version no question about today can reach. An
operator who means to file a historical version supplies the window in the request, which wins.

Failure classification is the other load-bearing decision. A deterministic fault (corrupt,
encrypted, unparseable, empty, injected) quarantines for human review; a dependency fault
(object store or model server down) fails retryably, and `claim_pending` re-claims it up to
`MAX_ATTEMPTS`, after which it quarantines so it becomes visible instead of sitting in a
state nobody lists. Collapsing the two would let one Cortex outage bury a day of good
documents in a queue nobody re-runs.

Control flow: `_pipeline` raises on any failure and the handlers in `ingest_object` turn that
into a typed outcome, so there is exactly one place where a job's state is persisted and
audited. Every path through ingestion is recorded - including an unexpected exception, which
used to escape and leave the job in RUNNING with no audit row at all.

Two guards bound a job's life. Right before the store write the pipeline asks the job store
whether this worker still holds the claim; a lost claim ends the run without a store, a job
update or an audit row, because the job now belongs to another worker. The whole run is also
under a deadline (`IngestionDeps.job_deadline_seconds`); expiry is a retryable dependency
failure with detail code `job_deadline`. Note that a timed-out `asyncio.to_thread` parse keeps
running in its thread until it returns: cancellation cannot stop a thread. What stops a heavy
parse is the parser sandbox (`utinix_server.parser_sandbox`): it kills its child at the parse's
own deadline, and the worker refuses to start unless that worst case ends well inside this job
deadline, so a slow document fails as `parse_timeout` and never strands a parse past its job.
An in-process parser (text, tabular) has no such stop.

The store call publishes and completes the job in one transaction, so in the database the
version and the job's completion exist together or not at all, and a claim lost during the
write surfaces as `ClaimLost` with nothing published. The audit row is separate: a cancel or
crash after the commit can leave a completed job with no audit row.

The page quality check (`quality.check_text_layer`) runs on whichever extractor's output won,
which is what closes the fallback gap: a part-scanned PDF that only a fallback parser could
read still quarantines instead of being indexed without its scanned pages.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

from utinix.lens.internal.chunks import Chunk, chunk_document
from utinix.lens.internal.detect import check_office_container, detect_type, refine_container
from utinix.lens.internal.effective import effective_dates, resolve_window
from utinix.lens.internal.failures import FailureReason, FailureRecord, IngestionError
from utinix.lens.internal.injection import scan_for_injection, screen_chunks
from utinix.lens.internal.model import (
    BlockKind,
    DocumentMeta,
    MaskedDocument,
    ParsedDocument,
    as_masked,
    collapse_block_separators,
)
from utinix.lens.internal.normalize import normalize_document
from utinix.lens.internal.quality import check_text_layer, check_token_floor
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.lens.ports import (
    MAX_ATTEMPTS,
    SCAN_PENDING,
    AuditEntry,
    AuditPort,
    ChunkStorePort,
    ClaimLost,
    EmbedPort,
    ExtractorPort,
    ExtractorUnavailable,
    IngestionJob,
    JobState,
    JobStorePort,
    MaskBlock,
    MaskPort,
    NamedExtractor,
    ObjectNotReady,
    ObjectStorePort,
    StageObserver,
    StoredChunk,
)
from utinix.pulse import METRICS, span

_log = logging.getLogger("utinix.lens.pipeline")

# A sandbox failure's detail code, as the closed parse outcome it is counted under.
_SANDBOX_OUTCOMES = {
    "parse_timeout": "timeout",
    "parse_memory_cap": "memory_cap",
    "parser_crashed": "crashed",
    "parser_bad_reply": "bad_reply",
}

# Failures that stop the extractor chain (see `_is_final`). Memory cap (TOO_LARGE) and timeout
# are both final: a payload that exhausts memory in one parser is a bomb, and one that ran a full
# parse cap leaves no room in the job deadline for another parse, so trying the next parser only
# turned a clean `parse_timeout` into a retryable `job_deadline`. A sandbox crash (the child died
# quickly) and a typed failure such as pypdf's `pdf_parse_error` still fall through.
_FINAL_REASONS = frozenset({FailureReason.ENCRYPTED, FailureReason.TOO_LARGE})
_FINAL_DETAILS = frozenset(
    {
        "xml_entity_declaration",
        "xlsx_entity_declaration",
        "pptx_entity_declaration",
        "docx_bad_xml",
        "parse_timeout",
    }
)
_CRASH_DETAILS = frozenset({"parser_crashed", "parser_bad_reply"})

# Errors that mean "a dependency is down", not "this document is bad". Deliberately narrow:
# anything broader would classify a bug in our own code as a retryable outage and spin on it.
_TRANSIENT_ERRORS: tuple[type[Exception], ...] = (ConnectionError, TimeoutError, OSError)

# The object store additionally signals "no such ref" by KeyError. That is transient at fetch
# time (Relay may not have finished writing) but would be a bug anywhere else, so it is only
# tolerated there.
_FETCH_ERRORS: tuple[type[Exception], ...] = (*_TRANSIENT_ERRORS, KeyError)

# Matches the window `detect_type` scans for a junk-prefixed PDF signature. A smaller slice
# would make that scan dead code.
_SNIFF_BYTES = 1024

_IST = ZoneInfo("Asia/Kolkata")


def _today_in_ist() -> date:
    """Today's date where the documents are in force: an end date is a day in India."""
    return datetime.now(_IST).date()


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
    job_deadline_seconds: float = 900.0
    today: Callable[[], date] = _today_in_ist
    observer: StageObserver | None = None
    """Dev tooling only (see `StageObserver`); None in the worker, so production pays nothing."""


class _Lap:
    """Times the stretch since the last mark and reports it to the observer, if there is one."""

    def __init__(self, deps: IngestionDeps) -> None:
        self._observer = deps.observer
        self._last = time.perf_counter()

    def mark(self, name: str, artefact: object) -> None:
        now = time.perf_counter()
        if self._observer is not None:
            self._observer.on_stage(name, now - self._last, artefact)
        self._last = now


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


def document_family(job: IngestionJob) -> str:
    """The logical document this version belongs to.

    Absent an explicit family, derive a stable one by hashing the source rather than embedding
    it. This value is an indexed key written to an append-only log retained 180 days (I-11),
    and a filename such as `aadhaar-1234-5678-9012-ramesh.pdf` would otherwise put an
    identifier and a person's name straight into it, against I-1 and I-6. Hashing keeps the
    "same path supersedes rather than duplicates" property the derivation exists for.
    """
    if job.doc_family_id:
        return job.doc_family_id
    source = job.filename or job.object_ref
    digest = hashlib.sha256(f"{job.collection_id}\x00{source}".encode()).hexdigest()
    return f"auto:{digest[:32]}"


def _seed_meta(media_type: str) -> DocumentMeta:
    """Seed metadata for an extractor.

    The title is deliberately empty rather than the filename: the filename is caller-supplied,
    routinely carries identifiers, and `meta` is persisted with the chunks. A real title comes
    from the document's own first heading after extraction, and is masked with everything else.
    """
    return DocumentMeta(title="", media_type=media_type)


def _parser_of(extractor: ExtractorPort) -> str:
    """The extractor's parser name, else its class name: a code identifier, never content."""
    return (
        extractor.parser_name if isinstance(extractor, NamedExtractor) else type(extractor).__name__
    )


def _parse_outcome(error: BaseException) -> str:
    if isinstance(error, ExtractorUnavailable):
        return "unavailable"
    if isinstance(error, IngestionError):
        return _SANDBOX_OUTCOMES.get(error.detail_code, "failed")
    return "failed"


def _is_final(error: IngestionError) -> bool:
    """Whether no other extractor should try this payload after `error`.

    Final: a password the user must supply, a size or memory cap, a sandbox timeout, and an
    entity declaration or unreadable XML inside the package (hostile input). Anything else, such
    as pypdf failing on a broken xref or a sandbox crash, is one parser's limit and falls through.
    """
    return error.reason in _FINAL_REASONS or error.detail_code in _FINAL_DETAILS


def _outranks(error: IngestionError, held: IngestionError) -> bool:
    """Whether `error` should replace `held` as the reported failure."""
    if _is_final(error) != _is_final(held):
        return _is_final(error)
    return held.detail_code in _CRASH_DETAILS and error.detail_code not in _CRASH_DETAILS


async def _extract(
    candidates: tuple[ExtractorPort, ...], payload: bytes, meta: DocumentMeta
) -> tuple[ParsedDocument, str]:
    """Try each candidate in order and report the failure that decided the outcome; on success
    return the document and the name of the parser that produced it.

    That is the final failure that stopped the chain if there was one, else the first typed
    failure (candidates are ordered most specific first), with a typed extractor failure
    preferred over a sandbox crash. Reporting the last meant a specific `encrypted` was
    overwritten by a generic `unsupported_type` from a fallback handler that never could work.

    Handlers run in a worker thread: `ExtractorPort.parse` is synchronous, and OCR at the
    measured ~2 pages/s would otherwise block the event loop for ~25 s on a 50-page scan,
    stalling every other request this worker is serving.

    Each attempt is counted by parser and outcome, and the whole stage is one `lens.extract`
    span carrying only the parser name, the page count and the outcome (I-1).
    """
    first: IngestionError | None = None
    with span("lens.extract") as stage:
        for extractor in candidates:
            parser, started = _parser_of(extractor), time.perf_counter()
            try:
                document = await asyncio.to_thread(extractor.parse, payload, meta)
            except IngestionError as error:
                METRICS.lens_parse(parser, _parse_outcome(error), time.perf_counter() - started)
                if first is None or _outranks(error, first):
                    first = error
                    stage.set_attribute("utinix.parser", parser)
                    stage.set_attribute("utinix.outcome", _parse_outcome(error))
                if _is_final(error):
                    break  # a hostile, locked or too slow file does not get a second parser
            except Exception as error:
                METRICS.lens_parse(parser, _parse_outcome(error), time.perf_counter() - started)
                stage.set_attribute("utinix.parser", parser)
                stage.set_attribute("utinix.outcome", _parse_outcome(error))
                raise
            else:
                METRICS.lens_parse(parser, "ok", time.perf_counter() - started)
                stage.set_attribute("utinix.parser", parser)
                stage.set_attribute("utinix.pages", len(document.pages))
                stage.set_attribute("utinix.outcome", "ok")
                return document, parser
    raise (
        first if first is not None else IngestionError(FailureReason.UNSUPPORTED_TYPE, "no_handler")
    )


async def _mask_document(mask: MaskPort, document: ParsedDocument) -> MaskedDocument:
    """Mask every stored field of a document, keeping its structure.

    All blocks go to the masker together, so an identifier split by a line break or a table
    cell is found; each block keeps its kind, level and page, and its breadcrumb its depth.
    Breadcrumbs, the title and table rows (rendered as blocks) all pass through the mask
    (I-6): nothing that reaches storage or the embedder skips it.
    """
    blocks = document.blocks
    # One call for the whole document. A title the extractor supplied goes first as a block of
    # its own, so it is read in context like everything else; a title taken from the first
    # heading is that heading block's masked text. Either way no identifier fragment survives
    # in `meta.title`, which is stored and prefixed to every embedding input (I-6).
    heading = next(
        (
            index
            for index, block in enumerate(blocks)
            if block.kind is BlockKind.HEADING and block.text.strip()
        ),
        None,
    )
    lead = [MaskBlock(document.meta.title)] if document.meta.title else []
    sent = [*lead, *(MaskBlock(collapse_block_separators(b.text), b.path) for b in blocks)]
    masked_all, hits = await mask.mask_blocks(sent)
    masked_title = tuple(masked_all[: len(lead)])
    masked_blocks = masked_all[len(lead) :]
    if len(masked_all) != len(sent) or any(
        len(masked.path) != len(block.path)
        for masked, block in zip(masked_blocks, blocks, strict=True)
    ):
        raise IngestionError(FailureReason.EXTRACTION_FAILED, "mask_reshaped_document")

    if masked_title:
        title = masked_title[0].text
    elif heading is not None:
        title = masked_blocks[heading].text.strip()
    else:
        title = ""
    return as_masked(
        meta=replace(document.meta, title=title),
        blocks=tuple(
            replace(block, text=masked.text, path=masked.path)
            for block, masked in zip(blocks, masked_blocks, strict=True)
        ),
        redaction_count=hits,
    )


async def _embed_and_store(
    deps: IngestionDeps,
    job: IngestionJob,
    document: MaskedDocument,
    chunks: tuple[Chunk, ...],
    content_sha256: str,
) -> None:
    """One batched embedding call for the whole document, then one write."""
    # The header goes into the embedding only; what is stored (and cited) is the raw span.
    title = document.meta.title
    lap = _Lap(deps)
    embeddings = await deps.embedder.embed([chunk.embed_text(title) for chunk in chunks])
    lap.mark("embed", embeddings)
    # Right before the write, after the slowest stage: a job reaped and handed to a second
    # worker must not publish a second copy of the document.
    with _dependency("claim_check"):
        held = await deps.jobs.still_held(job)
    if not held:
        raise ClaimLost
    stored = tuple(
        StoredChunk(
            ordinal=chunk.ordinal,
            text=chunk.text,
            breadcrumb=chunk.breadcrumb,
            page=chunk.page,
            span=chunk.span,
            embedding=embedding,
            boxes=chunk.boxes,
            flags=chunk.flags,
        )
        for chunk, embedding in zip(chunks, embeddings, strict=True)
    )
    effective_from, effective_to = resolve_window(
        job.effective_from, job.effective_to, document.meta
    )
    await deps.chunks.write(
        collection_id=job.collection_id,
        doc_family_id=document_family(job),
        meta=replace(document.meta, effective_from=effective_from, effective_to=effective_to),
        chunks=stored,
        content_sha256=content_sha256,
    )
    lap.mark("store", None)


async def _pipeline(deps: IngestionDeps, job: IngestionJob) -> _Outcome:
    """Run the stages. Raises `IngestionError` or `_DependencyDown` on any failure."""
    with _dependency("object_fetch", errors=_FETCH_ERRORS):
        payload = await deps.objects.fetch(job.object_ref)
    lap = _Lap(deps)

    detected = await asyncio.to_thread(
        refine_container, payload, detect_type(payload[:_SNIFF_BYTES], job.filename)
    )
    check_office_container(payload, detected.media_type)  # before any expansion of the package
    lap.mark("detect", detected)
    candidates = deps.registry.resolve(detected.media_type)
    if not candidates:
        raise IngestionError(FailureReason.UNSUPPORTED_TYPE, detected.media_type.replace("/", "_"))

    with _dependency("extract", errors=(ExtractorUnavailable,)):
        document, parser = await _extract(candidates, payload, _seed_meta(detected.media_type))
    lap.mark("extract", (document, parser))
    if document.pages:
        check_text_layer(document)
    lap.mark("quality", document)
    # After the quality check, which reads the raw text for garbling; before the empty check,
    # so a document that is only controls or running lines is rejected as empty.
    document, _dropped = normalize_document(document)
    lap.mark("normalize", document)
    if document.is_empty():
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_extractable_text")
    check_token_floor(document)  # every type, on what normalisation left

    found_from, found_to = effective_dates(document)
    document = replace(
        document,
        meta=replace(
            document.meta,
            effective_from=document.meta.effective_from or found_from,
            effective_to=document.meta.effective_to or found_to,
        ),
    )
    if job.effective_to is None:
        _, text_end = resolve_window(job.effective_from, None, document.meta)
        if text_end is not None and text_end < deps.today():
            # The last day in force is already behind us. Request dates win, so only a
            # text-derived end gets here; `effective_to` is inclusive, so today is still in force.
            raise IngestionError(FailureReason.CORRUPT, "expired_in_text")

    detector = scan_for_injection(document)
    lap.mark("injection", detector)
    if detector is not None:
        raise IngestionError(FailureReason.INJECTION_SUSPECTED, detector)

    with _dependency("mask"):
        masked = await _mask_document(deps.mask, document)
    lap.mark("mask", masked)

    content_sha256 = hashlib.sha256(masked.text().encode("utf-8")).hexdigest()
    chunks = chunk_document(masked)
    if not chunks:
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_chunks")
    chunks = screen_chunks(chunks)
    lap.mark("chunk", chunks)
    for chunk in chunks:
        for flag in chunk.flags or ():
            METRICS.lens_injection_flag(flag)

    with _dependency("dedup_lookup"):
        already_known = await deps.chunks.has_content(
            collection_id=job.collection_id,
            doc_family_id=document_family(job),
            content_sha256=content_sha256,
        )
    if already_known:
        # Report the count the family already holds rather than 0, which under-reported a
        # document that is in fact fully indexed and made the API look like it lost it.
        return _Outcome(
            state=JobState.SUCCEEDED,
            chunk_count=len(chunks),
            redaction_count=masked.redaction_count,
        )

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
    with _dependency("audit"):
        await deps.audit.record(
            AuditEntry(
                event="document_ingested"
                if outcome.state is JobState.SUCCEEDED
                else "document_rejected",
                collection_id=job.collection_id,
                doc_family_id=document_family(job),
                chunk_count=outcome.chunk_count,
                redaction_count=outcome.redaction_count,
                failure=outcome.failure,
            )
        )
    return finished


async def ingest_object(deps: IngestionDeps, job: IngestionJob) -> IngestionJob:
    """Run one job to completion. Never raises for a bad document; returns a typed outcome."""
    try:
        deadline = asyncio.timeout(deps.job_deadline_seconds)
        try:
            async with deadline:
                outcome = await _pipeline(deps, job)
        except TimeoutError as error:
            if not deadline.expired():
                raise
            # The deadline cancels the running task, which `_dependency` does not catch; the
            # `TimeoutError` only appears here, at the `asyncio.timeout` exit.
            raise _DependencyDown("job_deadline") from error
    except ClaimLost:
        _log.warning("lens.job.claim_lost")
        return job
    except IngestionError as error:
        outcome = _Outcome(state=JobState.QUARANTINED, failure=error.as_record())
    except ObjectNotReady:
        # The virus scan has not finished: wait, and do not count it against the job. The
        # queue's wait limit turns a scan that never finishes into a typed `scan_timeout`.
        outcome = _Outcome(
            state=JobState.FAILED,
            failure=FailureRecord(
                reason=FailureReason.DEPENDENCY_UNAVAILABLE,
                detail_code=SCAN_PENDING,
                retryable=True,
            ),
        )
    except _DependencyDown as error:
        # `>` not `>=`: a job accumulates exactly MAX_ATTEMPTS FAILED outcomes (claims increment
        # attempts to 1..MAX) and the claim that pushes attempts past MAX is the one quarantined.
        exhausted = job.attempts > MAX_ATTEMPTS
        outcome = _Outcome(
            state=JobState.QUARANTINED if exhausted else JobState.FAILED,
            failure=FailureRecord(
                reason=FailureReason.DEPENDENCY_UNAVAILABLE,
                detail_code=error.stage,
                retryable=not exhausted,
            ),
        )
    except Exception as error:  # noqa: BLE001 - converts, does not swallow; see below
        # An ordinary bug in a handler used to escape here, skipping both the job update and
        # the audit row: the job sat in RUNNING forever and nothing recorded that the document
        # had been seen. This catch does not suppress the failure - it converts it into a
        # typed, persisted, audited quarantine, which is strictly more visible than an
        # unhandled traceback in a worker log. The exception type is the detail code; no
        # message is recorded, because a message can quote document text (I-1).
        outcome = _Outcome(
            state=JobState.QUARANTINED,
            failure=FailureRecord(
                reason=FailureReason.EXTRACTION_FAILED,
                detail_code=type(error).__name__,
                retryable=False,
            ),
        )
    return await _finish(deps, job, outcome)


async def run_pending_job(deps: IngestionDeps) -> IngestionJob | None:
    """Claim one runnable job and ingest it. Returns None when the queue is empty."""
    job = await deps.jobs.claim_pending()
    if job is None:
        return None
    return await ingest_object(deps, job)
