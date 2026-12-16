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
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable

from utinix.lens.internal.failures import FailureRecord
from utinix.lens.internal.model import DocumentMeta, ParsedDocument, Span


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
    """One request to ingest one stored object."""

    job_id: str
    collection_id: str
    object_ref: str
    doc_family_id: str | None = None
    state: JobState = JobState.PENDING
    chunk_count: int = 0
    failure: FailureRecord | None = None
    filename: str | None = None


@runtime_checkable
class ObjectStorePort(Protocol):
    """Reads the object Relay already stored. Lens never writes one."""

    async def fetch(self, object_ref: str) -> bytes: ...


@runtime_checkable
class MaskPort(Protocol):
    """Shield's masking. Returns the masked text and how many redactions were made.

    There is deliberately no inverse (invariant I-6).
    """

    async def mask(self, text: str) -> tuple[str, int]: ...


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

    async def has_content(self, *, collection_id: str, content_sha256: str) -> bool: ...


@runtime_checkable
class JobStorePort(Protocol):
    """Job state. The plan's call: Postgres-backed, so job state stays transactional."""

    async def create(self, job: IngestionJob, *, idempotency_key: str) -> IngestionJob: ...
    async def get(self, job_id: str) -> IngestionJob | None: ...
    async def find_by_key(self, idempotency_key: str) -> IngestionJob | None: ...
    async def update(self, job: IngestionJob) -> None: ...
    async def claim_pending(self) -> IngestionJob | None: ...
    async def list_quarantined(self, *, limit: int) -> tuple[IngestionJob, ...]: ...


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


@runtime_checkable
class ExtractorPort(Protocol):
    """One format handler.

    `parse` receives a seed `DocumentMeta` (media type, and a title derived from the object
    ref) and may return a document whose meta is enriched from the file's own contents.
    It raises `IngestionError` rather than returning a partial document.
    """

    @property
    def media_types(self) -> frozenset[str]: ...

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument: ...
