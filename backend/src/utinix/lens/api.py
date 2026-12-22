"""The public surface of the Lens layer: what other layers may call.

Everything else in `utinix.lens` is private. Callers get the pipeline, the dependency bundle
it needs, the chunk and job types, and the default handler registry - and nothing about how
any particular format is parsed.
"""

from __future__ import annotations

from utinix.lens.internal.chunks import Chunk, chunk_document
from utinix.lens.internal.extractors.tabular import TabularExtractor
from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.failures import FailureReason, FailureRecord, IngestionError
from utinix.lens.internal.model import (
    Block,
    BlockKind,
    DocumentMeta,
    MaskedDocument,
    PageFacts,
    ParsedDocument,
    Span,
)
from utinix.lens.internal.pipeline import (
    IngestionDeps,
    document_family,
    ingest_object,
    run_pending_job,
)
from utinix.lens.internal.registry import ExtractorRegistry
from utinix.lens.internal.wire import (
    WireError,
    document_from_wire,
    document_to_wire,
    failure_from_wire,
    failure_to_wire,
)
from utinix.lens.ports import (
    MAX_ATTEMPTS,
    AuditEntry,
    AuditPort,
    ChunkStorePort,
    Embedding,
    EmbedPort,
    ExtractorPort,
    ExtractorUnavailable,
    IngestionJob,
    JobState,
    JobStorePort,
    MaskPort,
    ObjectStorePort,
    PageCounter,
    StoredChunk,
)


def default_registry() -> ExtractorRegistry:
    """The handlers enabled by default.

    Specialised handlers are registered before general ones, because the registry resolves in
    registration order. Docling, OCR, email, archives and the catch-all join this list as
    they land, which is the whole point of routing by type.
    """
    return ExtractorRegistry((TextExtractor(), TabularExtractor()))


__all__ = [
    "MAX_ATTEMPTS",
    "AuditEntry",
    "AuditPort",
    "Block",
    "BlockKind",
    "Chunk",
    "ChunkStorePort",
    "DocumentMeta",
    "EmbedPort",
    "Embedding",
    "ExtractorPort",
    "ExtractorRegistry",
    "ExtractorUnavailable",
    "FailureReason",
    "FailureRecord",
    "IngestionDeps",
    "IngestionError",
    "IngestionJob",
    "JobState",
    "JobStorePort",
    "MaskPort",
    "MaskedDocument",
    "ObjectStorePort",
    "PageCounter",
    "PageFacts",
    "ParsedDocument",
    "Span",
    "StoredChunk",
    "WireError",
    "chunk_document",
    "default_registry",
    "document_family",
    "document_from_wire",
    "document_to_wire",
    "failure_from_wire",
    "failure_to_wire",
    "ingest_object",
    "run_pending_job",
]
