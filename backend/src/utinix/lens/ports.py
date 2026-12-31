"""Everything Lens needs from the outside world, as Protocols.

Lens is a domain layer: it owns no I/O and imports no sibling. Masking belongs to Shield,
embedding to Cortex, storage to Vault and the audit log to Audit, and `import-linter`'s
independence contract forbids importing any of them. So each arrives here as a Protocol that
the composition root satisfies with a real adapter, and that `fakes.py` satisfies in tests.

This is also the seam that keeps the pipeline honest: `ChunkStorePort.write` accepts a
`MaskedDocument`-derived chunk and nothing else, so storing unmasked text is a type error
rather than a review finding.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Final, Protocol, runtime_checkable

from utinix.lens.internal.failures import FailureRecord
from utinix.lens.internal.model import Box, DocumentMeta, PageRoute, ParsedDocument, Span
from utinix.lens.internal.profiles import Profile


class WorkerMustStop(Exception):
    """A dependency refused us for a reason no retry fixes (a rotated password, an unknown
    database). The document is not at fault: the pipeline judges nothing and the worker stops,
    so an operator sees one failed process instead of a queue of quarantined documents (#442).
    The message is a kind only, never a server's text."""


MAX_ATTEMPTS = 3
"""How many retryable failures a job may accumulate before it is quarantined as visible.

Shared by `JobStorePort.claim_pending` (which re-claims a retryable failure only while its
`attempts` are within this bound) and by the pipeline (which quarantines once they exceed it),
so the two halves of the transient/terminal split cannot drift apart. A job stops after this
many `FAILED` outcomes rather than retrying forever against a dependency that is never coming
back, while still surviving a brief outage.
"""


SCAN_PENDING = "scan_pending"
"""The detail code of a job that waits for its object's virus scan. Not a failure: the queue
puts it back without counting an attempt, until the wait limit (`scan_timeout`)."""


class ObjectNotReady(Exception):
    """The object has no clean scan verdict yet. Raised by `ObjectStorePort.fetch`. The job
    waits and is tried again later; it is neither corrupt nor a dependency outage."""


class ClaimLost(Exception):
    """The job's claim moved to another worker: the run must write nothing more.

    Raised by a port (the claim check, or a store write that finds the claim gone); the
    pipeline ends the run without updating the job or auditing it.
    """


@dataclass(frozen=True, slots=True)
class Embedding:
    """One chunk's vectors.

    Both legs are required: the plan's retrieval is hybrid (dense + sparse fused with the
    full-text leg by RRF), so an embedder that returns only `dense` silently halves recall.
    """

    dense: tuple[float, ...]
    sparse: Mapping[int, float]


@dataclass(frozen=True, slots=True)
class StoredChunk:
    """A chunk as it is handed to the store. Its text is already masked."""

    ordinal: int
    text: str
    breadcrumb: tuple[str, ...]
    page: int | None
    span: Span
    embedding: Embedding
    boxes: tuple[Box, ...] = ()
    """Where the chunk sits on its pages (0-1, top-left origin), at most 256; empty when unknown."""
    flags: tuple[str, ...] | None = None
    """Injection flag slugs (members of `utinix.pulse.INJECTION_FLAGS`), never text.

    None means "not known" and is what a chunk read back from Postgres reports: the Vault has no
    flags column yet, so the Postgres adapter does not persist them. Only the pipeline sets a
    tuple, and only the fake store keeps it.
    """

    @property
    def summarizable(self) -> bool:
        """Fails closed: unknown flags are not summarizable."""
        return self.flags == ()


class JobState(StrEnum):
    """Where an ingestion job is.

    `FAILED` is retryable (a dependency was down); `QUARANTINED` is terminal and waits for a
    human. Keeping them apart is what stops a model-server outage from burying good documents.

    `HELD` is a document read to the end whose table numbers the two OCR readers did not agree
    on. Its chunks are stored where search does not see them, and an owner accepts or rejects
    it. Nothing is read again on accept.
    """

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    QUARANTINED = "quarantined"
    HELD = "held"


@dataclass(frozen=True, slots=True)
class IngestionJob:
    """One request to ingest one stored object.

    `request_fingerprint` is a hash of the whole accepted request body. Idempotency has to
    compare the entire body, not a subset: a key reused with a different `doc_family_id`
    changes which document the new version supersedes, so replaying the first job would
    silently discard the second request.
    """

    job_id: str
    collection_id: str
    object_ref: str
    doc_family_id: str | None = None
    state: JobState = JobState.PENDING
    chunk_count: int = 0
    failure: FailureRecord | None = None
    filename: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    request_fingerprint: str | None = None
    attempts: int = 0
    profile: Profile = Profile.KNOWLEDGE
    """Which lane the job runs in. Knowledge is the default, so a job made before lanes existed
    (and every operator upload) keeps the behaviour it had."""
    declared_media_type: str | None = None
    """The Content-Type the client sent, if any. Never trusted: it can only add a refusal
    (`declared_type_mismatch`), never admit a file the bytes do not support."""
    hold_personal_data: bool = False
    """The collection holds a document in which Shield masked anything for its owner's review
    instead of publishing it (AD-KN-02). Set by the job store when the job is claimed."""
    replaces_version: str | None = None
    """Set when an owner asked for a file to be read again: the version whose passages the new
    reading replaces, whatever its text is. The version keeps its period in force."""


@runtime_checkable
class ObjectStorePort(Protocol):
    """Reads the object Relay already stored. Lens never writes one."""

    async def fetch(self, object_ref: str) -> bytes: ...


@dataclass(frozen=True, slots=True)
class MaskBlock:
    """What the masker sees of a block: its text and its breadcrumb. Lens keeps the block's
    kind, level and page itself and pairs them with the masked block by position."""

    text: str = field(repr=False)
    path: tuple[str, ...] = field(default=(), repr=False)


@runtime_checkable
class MaskPort(Protocol):
    """Shield's masking.

    ``mask_blocks`` reads the whole document's blocks as one text, so an identifier split by a
    line break or a table cell is found. It returns the same blocks in the same order, each
    with its breadcrumb at the same depth, and the number of redactions. ``mask`` is for one
    short string (the title). There is deliberately no inverse (invariant I-6).
    """

    async def mask(self, text: str) -> tuple[str, int]: ...

    async def mask_blocks(
        self, blocks: Sequence[MaskBlock]
    ) -> tuple[tuple[MaskBlock, ...], int]: ...


@runtime_checkable
class EmbedPort(Protocol):
    """Cortex's embedding service. Called once per batch of chunks, never once per chunk."""

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]: ...


class StoredMatch(StrEnum):
    """How a document about to be stored compares with the version its family has in force."""

    NEW = "new"
    """No version in force or to come has this text: publish one."""
    CURRENT = "current"
    """The same text in exactly the passages that would be written: nothing to do."""
    OUTDATED = "outdated"
    """The same text, but this pipeline cuts or labels its passages otherwise."""


@runtime_checkable
class ChunkStorePort(Protocol):
    """Vault's chunk store. One transaction per document."""

    async def write(
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
    ) -> None: ...

    async def compare(
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        version: str | None = None,
    ) -> StoredMatch:
        """Compare a document with what this family already holds, or with `version` only (the
        one a re-read replaces: another version's text is no match), before it is embedded: the
        chunks' embeddings are empty and are not compared. `content_sha256` is of the masked
        text. A copy with no pages, no boxes or no headings at all, where the stored passages
        have them, is `CURRENT`: a plain-text copy does not replace the PDF's or Word file's.

        Scoped to the family, not only the collection: the write is keyed on the family, so a
        lookup keyed only on content reported a hit for the same bytes under a different
        family and then stored nothing for that family - the document silently vanished while
        the job reported success.
        """
        ...

    async def is_published(self, *, collection_id: str, doc_family_id: str) -> bool:
        """Whether the family has a version people can search now, or will: a file with pages
        missing does not take its place."""
        ...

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
        """Replace the passages of the version that holds this text (`OUTDATED`), or of
        `version` whatever its text is (a re-read an owner asked for).

        The version keeps its identity and its period: the dates in `meta` are not used. If no
        version holds the text any more, nothing is written and `ConnectionError` is raised, so
        that the retry compares again. A `version` that is no longer in force is a typed
        refusal: no retry brings it back.
        """
        ...


@dataclass(frozen=True, slots=True)
class HeldTable:
    """One table whose numbers the two OCR readers did not agree on.

    A place and counts, never a value: there is no field a digit or a cell could travel in
    (I-1). The owner looks at the page itself to decide.
    """

    page: int
    bbox: tuple[float, float, float, float]
    """Where the table is on the page: left, top, right, bottom, each a fraction of the page."""
    numbers: int
    """Distinct numbers in the table as the vision model read it."""
    missing: int
    """Of those, how many line OCR did not find in the same place."""
    extra: int
    """Numbers line OCR found there that the table does not have."""
    substitutions: int = 0
    """Missing numbers that differ from an extra one by a digit or two: a likely misread."""
    unfinished: bool = False
    """True when the page held more numbers than one check compares."""


@runtime_checkable
class HeldStorePort(Protocol):
    """Vault's store for a document held for an owner's decision.

    One transaction, like `ChunkStorePort.write`, with two differences: the version is written
    where search and dedup do not see it, and `findings` is stored beside it. Accepting it (it
    becomes the version in force, as written) or rejecting it is the owner's act, outside Lens.

    `personal_data` holds a document for its collection's personal-data review instead
    (AD-KN-02): Shield masked something in it. It has no findings; one or the other, never both.
    """

    async def write_held(  # noqa: PLR0913 - one document's write, every argument a keyword
        self,
        *,
        collection_id: str,
        doc_family_id: str,
        meta: DocumentMeta,
        chunks: Sequence[StoredChunk],
        content_sha256: str,
        findings: Sequence[HeldTable],
        personal_data: bool = False,
    ) -> None: ...


class ReadKind(StrEnum):
    """What a file was to the reader."""

    TYPED = "typed"
    """A PDF whose own text was used on most of its pages."""
    SCANNED = "scanned"
    """A picture, or a PDF most of whose pages had to be read by OCR."""
    SPREADSHEET = "spreadsheet"
    DOCUMENT = "document"
    """Any other file that holds its own text: Word, slides, web pages, plain text."""


class Problem(StrEnum):
    """Why part of a file was not read cleanly."""

    NOT_READ = "not_read"
    SCRIPT_NOT_READ = "script_not_read"
    """Nothing here reads the script the deployment expects on it."""
    UNSURE = "unsure"
    """Read, and the reader was guessing in places: handwriting, a poor scan."""
    TABLE_NUMBERS = "table_numbers"
    """Two readers read different numbers in a table."""
    TABLE_UNCHECKED = "table_unchecked"
    """No second reader could check the numbers of a table."""
    PICTURE_NOT_READ = "picture_not_read"


MAX_CONCERNS: Final = 500
SCRIPTS: Final = frozenset(
    {
        "arabic", "bengali", "devanagari", "gujarati", "gurmukhi", "kannada", "latin",
        "malayalam", "meetei_mayek", "ol_chiki", "oriya", "tamil", "telugu",
    }
)  # fmt: skip
"""The scripts a report may name."""


@dataclass(frozen=True, slots=True)
class Concern:
    """One place an owner should look at. `page` is None when the file has no pages to name."""

    page: int | None
    problem: Problem


@dataclass(frozen=True, slots=True)
class ReadReport:
    """How well one file was read: counts, page numbers and codes from closed sets. There is no
    field a word of the document could travel in (I-1)."""

    kind: ReadKind
    pages: int | None
    """None for a file that has no pages."""
    parts: int
    """What was to be read: the pages (or the file, when it has none) and its pictures."""
    clean: int
    """Of those, how many were read with nothing in doubt."""
    tables: int = 0
    tables_clean: int = 0
    scripts: tuple[str, ...] = ()
    concerns: tuple[Concern, ...] = ()
    """The first `MAX_CONCERNS`; the counts are of all of them."""

    def __post_init__(self) -> None:
        if (
            self.parts < 1
            or not 0 <= self.clean <= self.parts
            or not 0 <= self.tables_clean <= self.tables
            or (self.pages is not None and self.pages < 1)
            or len(self.concerns) > MAX_CONCERNS
            or not SCRIPTS.issuperset(self.scripts)
        ):
            raise ValueError("read report: the values do not add up")

    @property
    def quality(self) -> int:
        """Read Quality in percent. Rounded down: 100 means nothing was in doubt."""
        return 100 * self.clean // self.parts


@runtime_checkable
class ReadReportPort(Protocol):
    """Vault's store of read reports, one for each job. Saving again replaces the report."""

    async def save(self, job_id: str, report: ReadReport) -> None: ...


@runtime_checkable
class JobStorePort(Protocol):
    """Job state. The plan's call: Postgres-backed, so job state stays transactional."""

    async def create(self, job: IngestionJob, *, idempotency_key: str) -> IngestionJob: ...
    async def get(self, job_id: str) -> IngestionJob | None: ...
    async def find_by_key(self, idempotency_key: str) -> IngestionJob | None: ...

    async def update(self, job: IngestionJob) -> bool:
        """Record the job's outcome. False: nothing was recorded, because this worker no longer
        holds the job (another one took it over, or it is finished already). The caller then
        writes nothing more for it: no Read Quality, no audit row."""
        ...

    async def claim_pending(self) -> IngestionJob | None:
        """Claim the next runnable job: a pending one, or a retryable failure under its cap.

        Without re-claiming retryable failures the transient/terminal split has no
        operational effect at all - one embedding-service outage would bury a document in a
        state nobody retries and `list_quarantined` does not show.
        """
        ...

    async def list_quarantined(self, *, limit: int) -> tuple[IngestionJob, ...]: ...

    async def still_held(self, job: IngestionJob) -> bool:
        """True while this worker still holds the job's claim.

        Checked right before the store stage: a job reaped and handed to a second worker must
        not publish a second copy of the document.
        """
        ...


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """One append-only record of an ingestion outcome.

    Identifiers and counts only. There is deliberately no field through which document text,
    a filename or an identifier value could reach an audit row (invariant I-1), which is why
    this is a closed type rather than a free-form mapping.
    """

    event: str
    collection_id: str
    doc_family_id: str
    chunk_count: int
    redaction_count: int
    failure: FailureRecord | None = None


@runtime_checkable
class AuditPort(Protocol):
    """The append-only record of what was ingested."""

    async def record(self, entry: AuditEntry) -> None: ...


class ExtractorUnavailable(ConnectionError):
    """The parser could not run at all; the pipeline retries this as an outage.

    Distinct from a plain `OSError` raised for a bad file, which is quarantined, not retried.
    """


@runtime_checkable
class ExtractorPort(Protocol):
    """One format handler.

    `parse` receives a seed `DocumentMeta` (the media type, and an empty title - the title is
    taken from the document's own first heading afterwards and masked, never from the
    caller-supplied filename) and may return a document whose meta is enriched from the file's
    own contents. It raises `IngestionError` rather than returning a partial document.
    """

    @property
    def media_types(self) -> frozenset[str]: ...

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument: ...


@runtime_checkable
class PageCounter(Protocol):
    """An extractor that can count a document's pages cheaply, before it parses them.

    The parser sandbox sizes a parse's deadline from this count; None means unknown.
    """

    def count_pages(self, payload: bytes, meta: DocumentMeta) -> int | None: ...


@runtime_checkable
class StageObserver(Protocol):
    """Watches the pipeline's stages. For dev tooling only: the worker never sets it.

    ``on_stage`` is called after each stage that completed, in pipeline order (``detect``,
    ``extract``, ``quality``, ``normalize``, ``injection``, ``mask``, ``chunk``, ``embed``,
    ``store``), with the stage's real output. The artefacts of the early stages are PRE-MASK:
    they hold the document's raw text and identifiers (I-6), so an observer must never log,
    export or keep them beyond a local developer's own output folder.
    ``extract`` carries ``(ParsedDocument, parser_name)``; a stage that fails raises and is not
    reported. An exception from the observer fails that job.
    """

    def on_stage(self, name: str, seconds: float, artefact: object) -> None: ...


@runtime_checkable
class NamedExtractor(Protocol):
    """An extractor that names its parser (``docling``, ``pypdf``, ...) for telemetry.

    Optional: an `ExtractorPort` without it is reported as ``other``. The name is a closed
    identifier, never derived from a document.
    """

    @property
    def parser_name(self) -> str: ...


MAX_OCR_REGIONS = 5_000
"""Most regions one page may hold. A dense gazette page has a few hundred lines; a reply with
more is a broken or hostile reader, and is refused before anything is built from it."""


@dataclass(frozen=True, slots=True)
class PageImage:
    """One page as a picture, for an OCR reader. `data` is an encoded PNG or JPEG.

    Pre-mask content (I-6): it goes to the OCR port and nowhere else, and is kept out of reprs.
    """

    page: int
    data: bytes = field(repr=False)
    width: int
    height: int
    media_type: str = "image/png"

    def __post_init__(self) -> None:
        if self.page < 1 or self.width < 1 or self.height < 1 or not self.data:
            msg = "invalid page image"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class OcrRegion:
    """One thing an OCR reader found on a page.

    `label` is the reader's own layout label folded to a slug (``text``, ``table``, ``header``,
    ``line`` ...). `bbox` is in pixels of the image that was read. `content` is the text, or
    for a ``table`` the reader's HTML. `confidence` is None when the reader reports none.
    """

    label: str
    content: str = field(repr=False)
    bbox: tuple[float, float, float, float] | None = None
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class OcrPage:
    """What an OCR reader returned for one page: its regions in reading order."""

    page: int
    width: int
    height: int
    regions: tuple[OcrRegion, ...]
    engine: str
    """The reader's name and version as a slug (``paddleocr-vl-1.8``): a code identifier."""
    unsure: float | None = None
    """The share of the page's tokens the vision model gave less than an even chance; None when
    the reader does not say. For the Read Quality report only: the gate does not judge by it."""

    def __post_init__(self) -> None:
        if self.page < 1 or self.width < 1 or self.height < 1:
            msg = "invalid OCR page"
            raise ValueError(msg)
        if len(self.regions) > MAX_OCR_REGIONS:
            msg = "OCR page: too many regions"
            raise ValueError(msg)


class OcrUnavailable(ConnectionError):
    """The OCR reader could not be reached or did not answer in time: an outage, retried."""


@runtime_checkable
class OcrPort(Protocol):
    """Cortex's OCR readers: line OCR (`PageRoute.OCR_LITE`) and the page-level vision model
    (`PageRoute.OCR_VLM`).

    `routes` says which are deployed, so the ladder never plans a route that does not exist.
    `read_page` raises `OcrUnavailable` (or another transport error) for an outage, and
    `ValueError` for a reply it cannot make sense of; the ladder treats the second as that
    route failing on that page and tries the next one. `OverflowError` and `RecursionError`
    (a number too large, a reply nested too deep) are taken the same way.
    """

    @property
    def routes(self) -> frozenset[PageRoute]: ...

    async def read_page(
        self, image: PageImage, *, route: PageRoute, language_hints: Sequence[str]
    ) -> OcrPage:
        """Read one page by `route`.

        An implementation must honour cancellation promptly and must not swallow
        `asyncio.CancelledError`. When one page hits an outage the ladder cancels the reads
        of the other pages and waits for every one of them to finish before it reports the
        outage, so that no request outlives the job. That wait has no time limit: a read that
        ignores cancellation holds the job, and its retry, for as long as the read takes.
        """
        ...


@runtime_checkable
class PageRenderPort(Protocol):
    """Turns PDF pages into pictures for OCR.

    Synchronous like `ExtractorPort.parse`, and for the same reason run in a thread by the
    pipeline and inside the parser sandbox by the worker: rendering is a parser reading a
    hostile file. Raises `IngestionError` for a file it cannot render.
    """

    def render(
        self, payload: bytes, pages: Sequence[int], *, dpi: int
    ) -> tuple[PageImage, ...]: ...


MAX_PICTURES_PER_READ = 16
"""Most pictures one `PictureReadPort.read` call may ask for; a caller with more asks again."""


@runtime_checkable
class PictureReadPort(Protocol):
    """Fetches pictures embedded in a PPTX or DOCX file, for OCR.

    `ids` are `PictureRef.media` numbers from the document the same payload was parsed into.
    The answer is one `PageImage` per id, in the order asked, with `page` set to the id and
    `media_type` ``image/png`` or ``image/jpeg``; the bytes are the file's own, not re-encoded.
    Raises `IngestionError` for an id the file does not have, a picture that is neither PNG nor
    JPEG or is over the size caps, or more than `MAX_PICTURES_PER_READ` ids: so ask only for
    references whose `format`, `size_bytes` and pixel size make them readable.

    Asynchronous, unlike `PageRenderPort`: the worker's adapter runs the read in a sandboxed
    child and waits for it off the event loop itself. Pre-mask content (I-6), like a page image.
    """

    async def read(self, payload: bytes, ids: Sequence[int]) -> tuple[PageImage, ...]: ...
