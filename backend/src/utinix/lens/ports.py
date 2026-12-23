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
from typing import Protocol, runtime_checkable

from utinix.lens.internal.failures import FailureRecord
from utinix.lens.internal.model import Box, DocumentMeta, ParsedDocument, Span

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
    """

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    QUARANTINED = "quarantined"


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

    async def has_content(
        self, *, collection_id: str, doc_family_id: str, content_sha256: str
    ) -> bool:
        """Whether this family already holds exactly these bytes.

        Scoped to the family, not only the collection: the write is keyed on the family, so a
        lookup keyed only on content reported a hit for the same bytes under a different
        family and then stored nothing for that family - the document silently vanished while
        the job reported success.
        """
        ...


@runtime_checkable
class JobStorePort(Protocol):
    """Job state. The plan's call: Postgres-backed, so job state stays transactional."""

    async def create(self, job: IngestionJob, *, idempotency_key: str) -> IngestionJob: ...
    async def get(self, job_id: str) -> IngestionJob | None: ...
    async def find_by_key(self, idempotency_key: str) -> IngestionJob | None: ...
    async def update(self, job: IngestionJob) -> None: ...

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
