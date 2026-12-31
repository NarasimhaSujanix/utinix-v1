"""The ingestion pipeline.

Stage order:

    fetch -> intake gate -> route -> extract -> page limit -> OCR ladder -> text-layer check
          -> normalize -> reject-if-empty -> dates -> screen -> mask -> chunk -> compare -> embed
          -> claim check -> store -> audit

One pipeline, two profiles. A job runs in the Chat or the Knowledge lane (`IngestionJob.profile`)
and the lane only chooses settings (`profiles.py`): what the intake gate admits, the deadline
and what its expiry means, which parsers and OCR routes are tried and in which order, and
whether a clause may be chunked across a page break. No stage has a second implementation.

**The intake gate runs before any parser** (`intake.admit`): size, filename, type by
signature, archive and bomb limits, encryption and active content, all from bounded reads of
the bytes. It fails closed with a typed reason, so a file a parser never should have opened
is refused in the worker without one being started.

**OCR is per page, and before the text-layer check.** Pages with no usable text layer are read
by the OCR ladder (`ladder.py`) and merged back among the pages that had one. The check that
used to refuse a scan then sees a document whose scanned pages have text. With no OCR port the
ladder does nothing and that check refuses as it always did.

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

**The same text again gets this pipeline's passages.** It only ends the job when the stored
passages are also what would be written now. Otherwise they are replaced in place, and the
version keeps its period. Other text is always a new version, never a replacement: nothing here
can tell a better reading of a file from a worse one.

The exception is a re-read an owner asked for (`IngestionJob.replaces_version`): a person has
judged the old reading, so the new one takes its place in the same version. Its period stays, and
if the new reading fails, left out a page or a picture, has table numbers in doubt, or has
personal data in a collection that holds such documents for review, the old passages stay too.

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
update or an audit row, because the job now belongs to another worker. A run that ends without
reaching the store (a refusal, or text that is stored already) learns the same from the job
update, which says whether the outcome was recorded; when it was not, no Read Quality is saved
and nothing is audited. The whole run is also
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
from functools import partial
from typing import Final
from zoneinfo import ZoneInfo

from utinix.lens.internal.chunks import Chunk, chunk_document
from utinix.lens.internal.crosscheck import TableCheck
from utinix.lens.internal.effective import effective_dates, resolve_window
from utinix.lens.internal.failures import FailureReason, FailureRecord, IngestionError
from utinix.lens.internal.injection import scan_for_injection, screen_chunks
from utinix.lens.internal.intake import IMAGE_MEDIA_TYPES, admit, check_page_limit
from utinix.lens.internal.ladder import OcrDeps, read_pages, refusal_detail
from utinix.lens.internal.model import (
    BlockKind,
    DocumentMeta,
    MaskedDocument,
    PageFacts,
    ParsedDocument,
    as_masked,
    collapse_block_separators,
)
from utinix.lens.internal.normalize import normalize_document
from utinix.lens.internal.pictures import read_pictures, readable_pictures
from utinix.lens.internal.profiles import (
    CHAT,
    PIPELINE_VERSION,
    Profile,
    ProfileSettings,
    default_settings,
)
from utinix.lens.internal.quality import check_text_layer, check_token_floor, ocr_reasons
from utinix.lens.internal.read_report import ReadNotes
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.lens.ports import (
    MAX_ATTEMPTS,
    SCAN_PENDING,
    AuditEntry,
    AuditPort,
    ChunkStorePort,
    ClaimLost,
    Embedding,
    EmbedPort,
    ExtractorPort,
    ExtractorUnavailable,
    HeldStorePort,
    HeldTable,
    IngestionJob,
    JobState,
    JobStorePort,
    MaskBlock,
    MaskPort,
    NamedExtractor,
    ObjectNotReady,
    ObjectStorePort,
    ReadReportPort,
    StageObserver,
    StoredChunk,
    StoredMatch,
    WorkerMustStop,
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

IMAGE_PARSER = "image"
"""The parser name recorded for a picture: no parser reads it, OCR does."""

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
    """The longest a job may run, OCR aside. A profile's own deadline applies when it is
    shorter; the profile's allowance per page read by OCR (`ocr_seconds_per_page`) is added."""
    today: Callable[[], date] = _today_in_ist
    ocr: OcrDeps | None = None
    """The OCR readers and the page renderer. None (no model server deployed) keeps the
    behaviour from before OCR: a scanned document is refused as needing it."""
    profiles: Callable[[Profile], ProfileSettings] = default_settings
    """The settings of each lane. A deployment that needs other limits passes its own."""
    observer: StageObserver | None = None
    """Dev tooling only (see `StageObserver`); None in the worker, so production pays nothing."""
    reports: ReadReportPort | None = None
    """Where the Read Quality of each file is kept, refused files included. None keeps none."""
    held_store: HeldStorePort | None = None
    """Where a document with a digit mismatch is kept for an owner to decide. None (Vault has no
    held store yet) keeps the behaviour from before: such a document is refused."""


@dataclass(frozen=True, slots=True)
class AttachmentDeps:
    """What reading a chat attachment needs: no job queue, no collection, no chunk store."""

    mask: MaskPort
    embedder: EmbedPort
    registry: ExtractorRegistry
    ocr: OcrDeps | None = None
    settings: ProfileSettings = CHAT


@dataclass(frozen=True, slots=True)
class Attachment:
    """A chat attachment read, masked, chunked and embedded. Everything in it is masked (I-6)."""

    chunks: tuple[StoredChunk, ...]
    title: str
    page_count: int | None
    redaction_count: int
    content_sha256: str
    """Of the masked text, as in the Knowledge lane: never a hash of the original."""
    flagged_count: int = 0
    """Passages left out because the injection screen flagged them. Ordinals keep their gaps."""


class AttachmentUnavailable(Exception):
    """A service this read needs (a parser child, OCR, the masker, the embedder) is down.

    The file is not at fault, so the caller may offer to try again. `stage` is a fixed code.
    """

    def __init__(self, stage: str) -> None:
        super().__init__(stage)
        self.stage = stage


class _Lap:
    """Times the stretch since the last mark and reports it to the observer, if there is one."""

    def __init__(self, observer: StageObserver | None) -> None:
        self._observer = observer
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
    refreshed: bool = False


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


def _image_document(media_type: str) -> ParsedDocument:
    """A picture as a document: one page, fully covered by an image, no text."""
    return ParsedDocument(
        meta=DocumentMeta(title="", media_type=media_type, page_count=1),
        pages=(PageFacts(page=1, text_chars=0, image_coverage=1.0),),
    )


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


_NOT_EMBEDDED: Final = Embedding(dense=(), sparse={})


def _stored(
    chunks: tuple[Chunk, ...], embeddings: tuple[Embedding, ...]
) -> tuple[StoredChunk, ...]:
    return tuple(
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


async def _require_claim(deps: IngestionDeps, job: IngestionJob) -> None:
    """End the run with `ClaimLost` unless this worker still holds the job."""
    with _dependency("claim_check"):
        claimed = await deps.jobs.still_held(job)
    if not claimed:
        raise ClaimLost


async def _embed_and_store(  # noqa: PLR0913 - one document's write and why it may be held
    deps: IngestionDeps,
    job: IngestionJob,
    document: MaskedDocument,
    chunks: tuple[Chunk, ...],
    content_sha256: str,
    *,
    findings: tuple[HeldTable, ...] = (),
    personal_data: bool = False,
    refresh: bool = False,
) -> None:
    """One batched embedding call for the whole document, then one write.

    `refresh` replaces the passages of the version that holds this text already.
    With `findings` the write goes to the held store, where search does not see it, and never
    to the chunk store: a document whose numbers are in doubt is not published by this path.
    `personal_data` does the same for a document its collection holds for review because
    Shield masked something in it; findings, when there are any, are the reason recorded.
    """
    # The header goes into the embedding only; what is stored (and cited) is the raw span.
    title = document.meta.title
    lap = _Lap(deps.observer)
    embeddings = await deps.embedder.embed([chunk.embed_text(title) for chunk in chunks])
    lap.mark("embed", embeddings)
    # Right before the write, after the slowest stage: a job reaped and handed to a second
    # worker must not publish a second copy of the document.
    await _require_claim(deps, job)
    effective_from, effective_to = resolve_window(
        job.effective_from, job.effective_to, document.meta
    )
    meta = replace(document.meta, effective_from=effective_from, effective_to=effective_to)
    if refresh:
        await deps.chunks.refresh(
            collection_id=job.collection_id,
            doc_family_id=document_family(job),
            meta=meta,
            chunks=_stored(chunks, embeddings),
            content_sha256=content_sha256,
            version=job.replaces_version,
        )
    elif not (findings or personal_data):
        await deps.chunks.write(
            collection_id=job.collection_id,
            doc_family_id=document_family(job),
            meta=meta,
            chunks=_stored(chunks, embeddings),
            content_sha256=content_sha256,
        )
    elif deps.held_store is None:
        # `_pipeline` asks the ladder to hold only when there is a held store, so this is a
        # wiring fault. Refuse; the other branch would publish numbers nobody agreed on, or
        # personal data the collection wants an owner to see first (fail closed).
        if findings:
            raise IngestionError(
                FailureReason.LOW_QUALITY, "digit_mismatch", pages=_held_pages(findings)
            )
        raise IngestionError(FailureReason.PERSONAL_DATA, _PERSONAL_DATA_REVIEW)
    else:
        await deps.held_store.write_held(
            collection_id=job.collection_id,
            doc_family_id=document_family(job),
            meta=meta,
            chunks=_stored(chunks, embeddings),
            content_sha256=content_sha256,
            findings=findings,
            personal_data=not findings,
        )
    lap.mark("store", None)


_PERSONAL_DATA_REVIEW: Final = "personal_data_review"


def _held_pages(findings: tuple[HeldTable, ...]) -> tuple[int, ...]:
    return tuple(sorted({finding.page for finding in findings}))


def _findings(checks: tuple[TableCheck, ...]) -> tuple[HeldTable, ...]:
    """What Vault stores about each held table: its place and counts, in page order."""
    return tuple(
        HeldTable(
            page=check.page,
            bbox=check.bbox,
            numbers=check.numbers,
            missing=check.missing,
            extra=check.extra,
            substitutions=check.substitutions,
            unfinished=check.unfinished,
        )
        for check in sorted(checks, key=lambda check: (check.page, check.bbox))
    )


def _no_extension(seconds: float) -> None:
    """For a caller that keeps no deadline."""


async def _read_document(  # noqa: PLR0913 - what one file is read with, all but four keywords
    deps: IngestionDeps | AttachmentDeps,
    payload: bytes,
    settings: ProfileSettings,
    lap: _Lap,
    *,
    filename: str | None,
    declared_media_type: str | None,
    extend: Callable[[float], None] = _no_extension,
    notes: ReadNotes,
) -> tuple[ParsedDocument, tuple[TableCheck, ...], dict[int, str]]:
    """Gate, route, extract, OCR and the text-layer check: bytes in, a readable document out.

    The second value is the tables the ladder held (`LadderResult.held`): empty unless the
    settings hold digit mismatches, and then the caller must not publish the document. The third
    is the pages left out (`LadderResult.unread`): empty unless the settings allow that, and then
    the caller must not publish the document before they are marked in its report.
    """
    # The gate: a hash and a scan of the whole payload, so off the event loop. Nothing has
    # been parsed yet, and nothing will be unless this returns.
    report = await asyncio.to_thread(
        admit,
        payload,
        filename,
        settings.intake,
        declared_media_type=declared_media_type,
    )
    lap.mark("detect", report)

    if report.media_type in IMAGE_MEDIA_TYPES:
        # A picture is one page with no text layer: nothing to parse, everything to OCR.
        document, parser = _image_document(report.media_type), IMAGE_PARSER
    else:
        candidates = tuple(
            extractor
            for extractor in deps.registry.resolve(report.media_type)
            if _parser_of(extractor) not in settings.excluded_parsers
        )
        if not candidates:
            raise IngestionError(
                FailureReason.UNSUPPORTED_TYPE, report.media_type.replace("/", "_")
            )
        with _dependency("extract", errors=(ExtractorUnavailable,)):
            document, parser = await _extract(candidates, payload, _seed_meta(report.media_type))
    lap.mark("extract", (document, parser))
    notes.opened(document)
    check_page_limit(document.meta.page_count or len(document.pages) or None, settings.intake)

    engines: tuple[str, ...] = ()
    held: tuple[TableCheck, ...] = ()
    unread: dict[int, str] = {}
    if document.pages:
        if deps.ocr is not None and settings.ocr_seconds_per_page:
            extend(settings.ocr_seconds_per_page * len(ocr_reasons(document)))
        with _dependency("ocr"):
            read = await read_pages(
                document, payload, settings, deps.ocr, image_size=report.image_size
            )
        notes.pages_read(document, read)
        if read.routes or read.unread:
            document, engines, held = read.document, read.engines, read.held
            unread = read.unread
            lap.mark("ocr", read)
        elif report.media_type in IMAGE_MEDIA_TYPES:
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "needs_ocr")
        try:
            check_text_layer(document)
        except IngestionError as error:
            if not unread:
                raise
            # Too little is left without them: they are why, so the owner is told where to look.
            detail, pages = refusal_detail(unread.values()), tuple(unread)
            raise IngestionError(FailureReason.LOW_QUALITY, detail, pages=pages) from error
    if document.pictures:
        document, engines = await _with_pictures(
            deps, payload, settings, document, engines, extend=extend, notes=notes
        )
        lap.mark("pictures", document)
    document = replace(
        document,
        meta=replace(
            document.meta, pipeline_version=PIPELINE_VERSION, extractors=(parser, *engines)
        ),
    )
    lap.mark("quality", document)
    return document, held, unread


async def _with_pictures(  # noqa: PLR0913 - one read step's inputs; see `_read_document`
    deps: IngestionDeps | AttachmentDeps,
    payload: bytes,
    settings: ProfileSettings,
    document: ParsedDocument,
    engines: tuple[str, ...],
    *,
    extend: Callable[[float], None],
    notes: ReadNotes,
) -> tuple[ParsedDocument, tuple[str, ...]]:
    """The pictures inside a slide deck or a Word file, read by OCR and put in place.

    A picture never refuses a document that has text of its own. A document that is only
    pictures is another matter: with none of them read there is nothing to index, and the
    refusal says why (no OCR deployed, or pictures OCR could not read) instead of "empty".
    """
    if deps.ocr is not None and settings.ocr_seconds_per_page:
        extend(settings.ocr_seconds_per_page * len(readable_pictures(document)))
    with _dependency("ocr", errors=(*_TRANSIENT_ERRORS, ExtractorUnavailable)):
        pictures = await read_pictures(document, payload, settings, deps.ocr)
    notes.pictures_read(pictures)
    if pictures.document.is_empty() and pictures.lost:
        if pictures.needs_ocr:
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "needs_ocr")
        raise IngestionError(FailureReason.LOW_QUALITY, "picture_quality")
    return pictures.document, tuple(dict.fromkeys((*engines, *pictures.engines)))


def _normalized(document: ParsedDocument, lap: _Lap) -> ParsedDocument:
    """Clean text, or a typed refusal when nothing worth indexing is left.

    After the quality check, which reads the raw text for garbling; before the empty check, so
    a document that is only controls or running lines is rejected as empty.
    """
    document, _dropped = normalize_document(document)
    lap.mark("normalize", document)
    if document.is_empty():
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_extractable_text")
    check_token_floor(document)  # every type, on what normalisation left
    return document


async def _masked_chunks(
    mask: MaskPort,
    document: ParsedDocument,
    settings: ProfileSettings,
    lap: _Lap,
    unread: frozenset[int] = frozenset(),
) -> tuple[MaskedDocument, tuple[Chunk, ...], str]:
    """Screen, mask and chunk: the masked document, its chunks and the hash of its text. No
    chunk runs over a page in `unread`, whose text is missing."""
    detector = scan_for_injection(document)
    lap.mark("injection", detector)
    if detector is not None:
        raise IngestionError(FailureReason.INJECTION_SUSPECTED, detector)

    with _dependency("mask"):
        masked = await _mask_document(mask, document)
    lap.mark("mask", masked)

    content_sha256 = hashlib.sha256(masked.text().encode("utf-8")).hexdigest()
    chunks = chunk_document(masked, join_pages=settings.join_pages, unread=unread)
    if not chunks:
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_chunks")
    if settings.max_chunks is not None and len(chunks) > settings.max_chunks:
        raise IngestionError(FailureReason.TOO_LARGE, "chunk_cap_exceeded")
    chunks = screen_chunks(chunks)
    lap.mark("chunk", chunks)
    for chunk in chunks:
        for flag in chunk.flags or ():
            METRICS.lens_injection_flag(flag)
    return masked, chunks, content_sha256


async def _keep_what_people_search(  # noqa: PLR0913 - what one reading leaves in doubt
    deps: IngestionDeps,
    job: IngestionJob,
    notes: ReadNotes,
    *,
    findings: tuple[HeldTable, ...],
    unread: dict[int, str],
    hold_personal: bool,
) -> None:
    """Refuse a reading, of text not stored yet, that would take the place of a better one."""
    detail = refusal_detail(unread.values())
    if job.replaces_version is None:
        if not unread:
            return
        with _dependency("dedup_lookup"):
            published = await deps.chunks.is_published(
                collection_id=job.collection_id, doc_family_id=document_family(job)
            )
        if published:
            # A new file with pages missing would close the version people search now.
            raise IngestionError(FailureReason.LOW_QUALITY, detail, pages=tuple(unread))
        return
    if findings:
        # New numbers, and in doubt. What people search now stays; the owner sees the pages.
        raise IngestionError(
            FailureReason.LOW_QUALITY, "digit_mismatch", pages=_held_pages(findings)
        )
    if lost := notes.lost():
        # Nor may a reading that left something out: it may be what people search for now.
        pages = tuple(concern.page for concern in lost if concern.page is not None)
        raise IngestionError(FailureReason.LOW_QUALITY, detail, pages=pages)
    if hold_personal:
        # Other text, and the collection wants personal data reviewed before it is searched.
        # A held draft cannot replace passages in place, so what people search now stays.
        raise IngestionError(FailureReason.PERSONAL_DATA, _PERSONAL_DATA_REVIEW)


async def _pipeline(
    deps: IngestionDeps, job: IngestionJob, extend: Callable[[float], None], notes: ReadNotes
) -> _Outcome:
    """Run the stages. Raises `IngestionError` or `_DependencyDown` on any failure."""
    with _dependency("object_fetch", errors=_FETCH_ERRORS):
        payload = await deps.objects.fetch(job.object_ref)
    lap = _Lap(deps.observer)
    settings = deps.profiles(job.profile)
    if deps.held_store is None and settings.hold_on_digit_mismatch:
        # Nowhere to keep a held document, so a digit mismatch stays a refusal.
        settings = replace(settings, hold_on_digit_mismatch=False)
    if deps.reports is None:
        # Nowhere to mark a page as missing, so a page nobody can read refuses the file.
        settings = replace(settings, max_unread_share=0.0)
    document, held, unread = await _read_document(
        deps,
        payload,
        settings,
        lap,
        filename=job.filename,
        declared_media_type=job.declared_media_type,
        extend=extend,
        notes=notes,
    )
    findings = _findings(held)
    document = _normalized(document, lap)
    notes.finished(document)

    found_from, found_to = effective_dates(document)
    document = replace(
        document,
        meta=replace(
            document.meta,
            effective_from=document.meta.effective_from or found_from,
            effective_to=document.meta.effective_to or found_to,
        ),
    )
    if job.effective_to is None and job.replaces_version is None:  # a re-read keeps its period
        _, text_end = resolve_window(job.effective_from, None, document.meta)
        if text_end is not None and text_end < deps.today():
            # The last day in force is already behind us. Request dates win, so only a
            # text-derived end gets here; `effective_to` is inclusive, so today is still in force.
            raise IngestionError(FailureReason.CORRUPT, "expired_in_text")

    masked, chunks, content_sha256 = await _masked_chunks(
        deps.mask, document, settings, lap, frozenset(unread)
    )

    with _dependency("dedup_lookup"):
        match = await deps.chunks.compare(
            collection_id=job.collection_id,
            doc_family_id=document_family(job),
            chunks=_stored(chunks, (_NOT_EMBEDDED,) * len(chunks)),
            content_sha256=content_sha256,
            version=job.replaces_version,
        )
    if match is StoredMatch.CURRENT:
        # Report the count the family already holds rather than 0, which under-reported a
        # document that is in fact fully indexed and made the API look like it lost it.
        return _Outcome(
            state=JobState.SUCCEEDED,
            chunk_count=len(chunks),
            redaction_count=masked.redaction_count,
        )

    # The same text has the same numbers, and they are published already: nothing to hold.
    refresh = match is StoredMatch.OUTDATED
    # The collection's personal-data rule (AD-KN-02): hold when Shield masked anything.
    hold_personal = job.hold_personal_data and masked.redaction_count > 0
    if not refresh:
        await _keep_what_people_search(
            deps, job, notes, findings=findings, unread=unread, hold_personal=hold_personal
        )
    refresh = refresh or job.replaces_version is not None
    if unread and deps.reports is not None and (marked := notes.report(None)) is not None:
        # Before the passages: people must not search a file with a gap that nothing marks.
        # Saving replaces the job's report and takes back its acceptance, so not for a job
        # another worker has taken over: the report there is that worker's.
        await _require_claim(deps, job)
        with _dependency("read_report"):
            await deps.reports.save(job.job_id, marked)
    with _dependency("embed_or_store"):
        await _embed_and_store(
            deps,
            job,
            masked,
            chunks,
            content_sha256,
            findings=findings,
            personal_data=hold_personal,
            refresh=refresh,
        )

    if findings and not refresh:
        # Read, masked and stored, but not published. The outcome names the reason and the
        # pages, so the owner who decides sees the same thing a refusal would have said.
        return _Outcome(
            state=JobState.HELD,
            chunk_count=len(chunks),
            redaction_count=masked.redaction_count,
            failure=FailureRecord(
                reason=FailureReason.LOW_QUALITY,
                detail_code="digit_mismatch",
                retryable=False,
                pages=_held_pages(findings),
            ),
        )
    if hold_personal and not refresh:
        return _Outcome(
            state=JobState.HELD,
            chunk_count=len(chunks),
            redaction_count=masked.redaction_count,
            failure=FailureRecord(
                reason=FailureReason.PERSONAL_DATA,
                detail_code=_PERSONAL_DATA_REVIEW,
                retryable=False,
            ),
        )
    return _Outcome(
        state=JobState.SUCCEEDED,
        chunk_count=len(chunks),
        redaction_count=masked.redaction_count,
        refreshed=refresh,
    )


_AUDIT_EVENTS: Final = {
    JobState.SUCCEEDED: "document_ingested",
    JobState.HELD: "document_held",
}


async def _save_report(
    deps: IngestionDeps, job: IngestionJob, outcome: _Outcome, notes: ReadNotes
) -> None:
    """Keep the Read Quality of a file that has its final outcome; a job that will run again has
    read nothing for good. The document is published by now, so a report that cannot be stored
    is counted and logged, and the file shows no quality until it is read again."""
    if deps.reports is None or outcome.state is JobState.FAILED:
        return
    report = notes.report(outcome.failure)
    if report is None:
        return
    try:
        await deps.reports.save(job.job_id, report)
    except _TRANSIENT_ERRORS as error:
        METRICS.lens_quality_finding("read_report_lost", 1)
        _log.warning("lens.read_report.lost", extra={"error.type": type(error).__name__})


async def _finish(
    deps: IngestionDeps, job: IngestionJob, outcome: _Outcome, notes: ReadNotes
) -> IngestionJob:
    """Persist the outcome and audit it. The single exit for every path through ingestion.
    Returns the job as it was claimed when the outcome was not recorded (the claim was lost)."""
    finished = replace(
        job, state=outcome.state, chunk_count=outcome.chunk_count, failure=outcome.failure
    )
    if not await deps.jobs.update(finished):
        # The job is another worker's now, or finished already: this outcome is not the job's.
        # As for a claim lost before the store, nothing more is written: a report saved here
        # would replace the newer one and take back the acceptance an owner gave it.
        _log.warning("lens.job.claim_lost")
        return job
    await _save_report(deps, job, outcome, notes)
    event = _AUDIT_EVENTS.get(outcome.state, "document_rejected")
    with _dependency("audit"):
        await deps.audit.record(
            AuditEntry(
                event="document_refreshed" if outcome.refreshed else event,
                collection_id=job.collection_id,
                doc_family_id=document_family(job),
                chunk_count=outcome.chunk_count,
                redaction_count=outcome.redaction_count,
                failure=outcome.failure,
            )
        )
    return finished


def _extend(deadline: asyncio.Timeout, seconds: float) -> None:
    """Move a running deadline `seconds` later."""
    when = deadline.when()
    if when is not None and not deadline.expired():
        deadline.reschedule(when + seconds)


async def ingest_object(deps: IngestionDeps, job: IngestionJob) -> IngestionJob:
    """Run one job to completion. Never raises for a bad document; returns a typed outcome."""
    notes = ReadNotes()
    try:
        settings = deps.profiles(job.profile)
        deadline = asyncio.timeout(min(deps.job_deadline_seconds, settings.deadline_seconds))
        try:
            async with deadline:
                outcome = await _pipeline(deps, job, partial(_extend, deadline), notes)
        except TimeoutError as error:
            if not deadline.expired():
                raise
            # The deadline cancels the running task, which `_dependency` does not catch; the
            # `TimeoutError` only appears here, at the `asyncio.timeout` exit.
            if settings.deadline_is_terminal:
                # Chat: someone is waiting for this file. Trying again would make them wait
                # the same minute for the same result, so the answer is a typed refusal.
                raise IngestionError(FailureReason.TIMEOUT, "job_deadline") from error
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
    except WorkerMustStop:
        raise  # the worker's configuration, not the document: judge nothing (#442)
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
    return await _finish(deps, job, outcome, notes)


async def read_attachment(
    deps: AttachmentDeps,
    payload: bytes,
    *,
    filename: str | None,
    declared_media_type: str | None = None,
) -> Attachment:
    """Read one chat attachment: the Chat lane, for the worker that stores its chunks.

    The same stages as a Knowledge ingestion, from the intake gate to the embeddings, with the
    Chat settings. What it leaves out belongs to a collection: versions, dates in force (an old
    circular may be attached and asked about), dedup, the claim and the store. The caller scopes
    what it stores to one chat and its owner (I-5).

    Raises `IngestionError` when the file is refused, time running out included: a typed reason
    to show, and trying again gives the same answer. Raises `AttachmentUnavailable` when a
    service is down.
    """
    # A chat has no report to mark a missing page in, whatever its settings say.
    settings, lap = replace(deps.settings, max_unread_share=0.0), _Lap(None)
    deadline = asyncio.timeout(settings.deadline_seconds)
    try:
        async with deadline:
            document, held, _ = await _read_document(
                deps,
                payload,
                settings,
                lap,
                filename=filename,
                declared_media_type=declared_media_type,
                notes=ReadNotes(),  # a chat keeps no report
            )
            if held:
                # A chat has no owner to hold a file for. Settings that hold here are a
                # mistake; the answer is the refusal the mismatch would have been.
                raise IngestionError(
                    FailureReason.LOW_QUALITY,
                    "digit_mismatch",
                    pages=tuple(sorted({check.page for check in held})),
                )
            document = _normalized(document, lap)
            masked, screened, sha256 = await _masked_chunks(deps.mask, document, settings, lap)
            # The chat's chunk store has no column for flags, so a flagged passage would reach
            # the answer model looking like any other. It is left out instead.
            chunks = tuple(chunk for chunk in screened if not chunk.flags)
            if not chunks:
                raise IngestionError(FailureReason.INJECTION_SUSPECTED, "all_chunks_flagged")
            title = masked.meta.title
            with _dependency("embed"):
                embeddings = await deps.embedder.embed([c.embed_text(title) for c in chunks])
    except _DependencyDown as error:
        raise AttachmentUnavailable(error.stage) from error
    except TimeoutError as error:
        if not deadline.expired():
            raise
        raise IngestionError(FailureReason.TIMEOUT, "job_deadline") from error
    return Attachment(
        chunks=_stored(chunks, embeddings),
        title=title,
        page_count=masked.meta.page_count,
        redaction_count=masked.redaction_count,
        content_sha256=sha256,
        flagged_count=len(screened) - len(chunks),
    )


async def run_pending_job(deps: IngestionDeps) -> IngestionJob | None:
    """Claim one runnable job and ingest it. Returns None when the queue is empty."""
    job = await deps.jobs.claim_pending()
    if job is None:
        return None
    return await ingest_object(deps, job)
