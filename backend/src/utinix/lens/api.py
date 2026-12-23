"""The public surface of the Lens layer: what other layers may call.

Everything else in `utinix.lens` is private. Callers get the pipeline, the dependency bundle
it needs, the chunk and job types, and the default handler registry - and nothing about how
any particular format is parsed.
"""

from __future__ import annotations

from utinix.lens.internal.chunks import Chunk, chunk_document
from utinix.lens.internal.detect import DetectedType, detect_type, refine_container
from utinix.lens.internal.extractors.docx import DocxExtractor
from utinix.lens.internal.extractors.jsondoc import JsonExtractor
from utinix.lens.internal.extractors.pdf import PdfExtractor
from utinix.lens.internal.extractors.tabular import TabularExtractor
from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.failures import FailureReason, FailureRecord, IngestionError
from utinix.lens.internal.model import (
    Block,
    BlockKind,
    DocumentMeta,
    MaskedDocument,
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
from utinix.lens.ports import (
    MAX_ATTEMPTS,
    AuditEntry,
    AuditPort,
    ChunkStorePort,
    Embedding,
    EmbedPort,
    ExtractorPort,
    IngestionJob,
    JobState,
    JobStorePort,
    MaskPort,
    ObjectStorePort,
    StoredChunk,
    WorkerMustStop,
)


def default_registry() -> ExtractorRegistry:
    """The handlers enabled by default.

    Specialised handlers are registered before general ones, because the registry resolves in
    registration order. Docling, OCR, email, archives and the catch-all join this list as
    they land, which is the whole point of routing by type.
    """
    return ExtractorRegistry(
        (
            PdfExtractor(),
            DocxExtractor(),
            JsonExtractor(),
            TextExtractor(),
            TabularExtractor(),
        )
    )


__all__ = [
    "MAX_ATTEMPTS",
    "AuditEntry",
    "AuditPort",
    "Block",
    "BlockKind",
    "Chunk",
    "ChunkStorePort",
    "DetectedType",
    "DocumentMeta",
    "EmbedPort",
    "Embedding",
    "ExtractorPort",
    "ExtractorRegistry",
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
    "ParsedDocument",
    "Span",
    "StoredChunk",
    "WorkerMustStop",
    "chunk_document",
    "default_registry",
    "detect_type",
    "document_family",
    "ingest_object",
    "refine_container",
    "run_pending_job",
]
