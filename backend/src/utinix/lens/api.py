"""The public surface of the Lens layer: what other layers may call.

Everything else in `utinix.lens` is private. Callers get the pipeline, the dependency bundle
it needs, the chunk and job types, the default handler registry and the handlers a worker
composes into its own - and nothing about how any particular format is parsed.
"""

from __future__ import annotations

from pathlib import Path

from utinix.lens.internal.chunks import Chunk, chunk_document
from utinix.lens.internal.detect import DOCLING_MEDIA_TYPES
from utinix.lens.internal.extractors.docx import DocxExtractor
from utinix.lens.internal.extractors.jsondoc import JsonExtractor
from utinix.lens.internal.extractors.pdf import PdfExtractor
from utinix.lens.internal.extractors.tabular import TabularExtractor
from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.extractors.xml import XmlExtractor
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
    SCAN_PENDING,
    AuditEntry,
    AuditPort,
    ChunkStorePort,
    ClaimLost,
    Embedding,
    EmbedPort,
    ExtractorPort,
    ExtractorUnavailable,
    IngestionJob,
    JobState,
    JobStorePort,
    MaskPort,
    ObjectNotReady,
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
    return ExtractorRegistry(
        (
            PdfExtractor(),
            DocxExtractor(),
            JsonExtractor(),
            XmlExtractor(),
            TextExtractor(),
            TabularExtractor(),
        )
    )


def docling_extractor(artifacts_path: str) -> ExtractorPort:
    """The Docling extractor for PDF, DOCX and PPTX, with its models already loaded.

    For the worker's parser child only. Docling and torch are imported here, inside the call,
    so importing this module never loads them into the API process (ADR 0026).
    """
    from utinix.lens.internal.extractors.docling import (  # noqa: PLC0415 - keeps Docling out of the API process
        DoclingExtractor,
    )

    extractor = DoclingExtractor(Path(artifacts_path))
    extractor.initialize_pipeline()
    return extractor


__all__ = [
    "DOCLING_MEDIA_TYPES",
    "MAX_ATTEMPTS",
    "SCAN_PENDING",
    "AuditEntry",
    "AuditPort",
    "Block",
    "BlockKind",
    "Chunk",
    "ChunkStorePort",
    "ClaimLost",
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
    "ObjectNotReady",
    "ObjectStorePort",
    "PageCounter",
    "PageFacts",
    "ParsedDocument",
    "Span",
    "StoredChunk",
    "TabularExtractor",
    "TextExtractor",
    "WireError",
    "XmlExtractor",
    "chunk_document",
    "default_registry",
    "docling_extractor",
    "document_family",
    "document_from_wire",
    "document_to_wire",
    "failure_from_wire",
    "failure_to_wire",
    "ingest_object",
    "run_pending_job",
]
