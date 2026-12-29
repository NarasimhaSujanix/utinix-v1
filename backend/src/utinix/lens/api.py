"""The public surface of the Lens layer: what other layers may call.

Everything else in `utinix.lens` is private. Callers get the pipeline, the dependency bundle
it needs, the chunk and job types, the default handler registry and the handlers a worker
composes into its own - and nothing about how any particular format is parsed.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from utinix.lens.internal.chunks import Chunk, chunk_document
from utinix.lens.internal.crosscheck import TableCheck, cross_check_tables, numbers_in
from utinix.lens.internal.detect import (
    DOCLING_MEDIA_TYPES,
    DOCX_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
    DetectedType,
    detect_type,
    refine_container,
)
from utinix.lens.internal.docir import (
    DOCIR_VERSION,
    DocBlock,
    DocIR,
    DocKind,
    DocPage,
    DocTable,
    ExtractorRun,
    blocks_from_docir,
    docir_from_parsed,
    docir_from_wire,
    docir_to_wire,
)
from utinix.lens.internal.extractors.docx import DocxExtractor
from utinix.lens.internal.extractors.jsondoc import JsonExtractor
from utinix.lens.internal.extractors.office_pictures import (
    MAX_PICTURE_BYTES,
    MAX_PICTURE_PIXELS,
    OfficePictureReader,
    media_part_names,
)
from utinix.lens.internal.extractors.pdf import PdfExtractor
from utinix.lens.internal.extractors.tabular import TabularExtractor
from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.extractors.xml import XmlExtractor
from utinix.lens.internal.failures import (
    RETRYABLE_REASONS,
    FailureReason,
    FailureRecord,
    IngestionError,
)
from utinix.lens.internal.filename import CheckedName, check_filename, generated_name
from utinix.lens.internal.intake import (
    IntakePolicy,
    IntakeReport,
    admit,
    check_page_limit,
    jpeg_size,
)
from utinix.lens.internal.ladder import LadderResult, OcrDeps, read_pages
from utinix.lens.internal.model import (
    Block,
    BlockKind,
    DocumentMeta,
    MaskedDocument,
    PageFacts,
    PageRoute,
    ParsedDocument,
    PictureFormat,
    PictureRef,
    Span,
)
from utinix.lens.internal.ocr import (
    OcrReplyError,
    docir_blocks,
    parse_html_table,
    parse_paddleocr_lines,
    parse_paddleocr_vl,
)
from utinix.lens.internal.ocr_quality import OcrVerdict, judge_page
from utinix.lens.internal.pipeline import (
    Attachment,
    AttachmentDeps,
    AttachmentUnavailable,
    IngestionDeps,
    document_family,
    ingest_object,
    read_attachment,
    run_pending_job,
)
from utinix.lens.internal.profiles import (
    CHAT,
    KNOWLEDGE,
    PIPELINE_VERSION,
    Profile,
    ProfileSettings,
    default_settings,
    idempotency_key,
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
    MAX_PICTURES_PER_READ,
    SCAN_PENDING,
    AuditEntry,
    AuditPort,
    ChunkStorePort,
    ClaimLost,
    Concern,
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
    ObjectNotReady,
    ObjectStorePort,
    OcrPage,
    OcrPort,
    OcrRegion,
    OcrUnavailable,
    PageCounter,
    PageImage,
    PageRenderPort,
    PictureReadPort,
    Problem,
    ReadKind,
    ReadReport,
    ReadReportPort,
    StageObserver,
    StoredChunk,
    StoredMatch,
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
            XmlExtractor(),
            TextExtractor(),
            TabularExtractor(),
        )
    )


def pdfium_extractor() -> ExtractorPort:
    """The PDFium text extractor, for the parser child; pypdfium2 loads here, not at import."""
    from utinix.lens.internal.extractors.pdfium_text import (  # noqa: PLC0415 - optional native library
        PdfiumTextExtractor,
    )

    return PdfiumTextExtractor()


def pdf_page_renderer() -> PageRenderPort:
    """The PDFium page renderer, for the parser child; pypdfium2 loads here, not at import."""
    from utinix.lens.internal.extractors.pdf_render import (  # noqa: PLC0415 - optional native library
        PdfiumPageRenderer,
    )

    return PdfiumPageRenderer()


def office_picture_reader() -> OfficePictureReader:
    """The reader of pictures embedded in PPTX and DOCX files, for the parser child."""
    return OfficePictureReader()


def xlsx_extractor() -> ExtractorPort:
    """The XLSX extractor. For the worker's parser child; openpyxl loads here, not at import."""
    from utinix.lens.internal.extractors.xlsx import (  # noqa: PLC0415 - optional library
        XlsxExtractor,
    )

    return XlsxExtractor()


def pptx_extractor() -> ExtractorPort:
    """The PPTX extractor. For the worker's parser child; python-pptx loads here, not at import."""
    from utinix.lens.internal.extractors.pptx import (  # noqa: PLC0415 - optional library
        PptxExtractor,
    )

    return PptxExtractor()


@dataclass(frozen=True, slots=True)
class RoutedParser:
    """One slot of the routing table: who parses which media types, and where it runs."""

    name: str
    factory: str  # "module:callable" taking no arguments (Docling takes its weights folder)
    media_types: frozenset[str]
    sandboxed: bool  # untrusted zip or PDF input runs in a child process; light parsers do not

    def build(self) -> ExtractorPort:
        """Make the extractor in this process. Sandboxed slots are built by the worker instead."""
        module, _, attribute = self.factory.partition(":")
        make = cast("type[ExtractorPort]", getattr(importlib.import_module(module), attribute))
        return make()


_API = "utinix.lens.api:"

# The routing table, in resolve order: the first slot that claims a media type is tried first,
# and the pipeline falls through to the next claimant on a recoverable failure. The worker builds
# its registry from this table and only inserts Docling (behind its flag) at the "docling" slot.
# PDFium comes before pypdf: it keeps each line (running-line removal and clause structure
# need them) and the character boxes citations highlight; pypdf returns a page as one joined
# paragraph, so it is the fallback for files PDFium refuses.
#   PDF   docling (flag), pdfium, pypdf      DOCX  Word reader, docling (flag)
#   PPTX  docling (flag), pptx               XLSX  xlsx
#   XML   xml          JSON  json            text, CSV: unchanged
ROUTED_PARSERS: tuple[RoutedParser, ...] = (
    RoutedParser("docx", _API + "DocxExtractor", frozenset({DOCX_MEDIA_TYPE}), sandboxed=True),
    RoutedParser("docling", _API + "docling_extractor", DOCLING_MEDIA_TYPES, sandboxed=True),
    RoutedParser("pdfium", _API + "pdfium_extractor", frozenset({PDF_MEDIA_TYPE}), sandboxed=True),
    RoutedParser("pypdf", _API + "PdfExtractor", frozenset({PDF_MEDIA_TYPE}), sandboxed=True),
    RoutedParser("xlsx", _API + "xlsx_extractor", frozenset({XLSX_MEDIA_TYPE}), sandboxed=True),
    RoutedParser("pptx", _API + "pptx_extractor", frozenset({PPTX_MEDIA_TYPE}), sandboxed=True),
    RoutedParser("text", _API + "TextExtractor", TextExtractor().media_types, sandboxed=False),
    RoutedParser(
        "tabular", _API + "TabularExtractor", TabularExtractor().media_types, sandboxed=False
    ),
    RoutedParser("json", _API + "JsonExtractor", JsonExtractor().media_types, sandboxed=False),
    RoutedParser("xml", _API + "XmlExtractor", XmlExtractor().media_types, sandboxed=False),
)


def docling_extractor(artifacts_path: str) -> ExtractorPort:
    """The Docling extractor for PDF, DOCX and PPTX, with its models already loaded.

    For the worker's parser child only. Docling and torch are imported here, inside the call,
    so importing this module never loads them into the API process (ADR 0031).
    """
    from utinix.lens.internal.extractors.docling import (  # noqa: PLC0415 - keeps Docling out of the API process
        DoclingExtractor,
    )

    extractor = DoclingExtractor(Path(artifacts_path))
    extractor.initialize_pipeline()
    return extractor


__all__ = [
    "CHAT",
    "DOCIR_VERSION",
    "DOCLING_MEDIA_TYPES",
    "KNOWLEDGE",
    "MAX_ATTEMPTS",
    "MAX_PICTURES_PER_READ",
    "MAX_PICTURE_BYTES",
    "MAX_PICTURE_PIXELS",
    "PIPELINE_VERSION",
    "RETRYABLE_REASONS",
    "ROUTED_PARSERS",
    "SCAN_PENDING",
    "Attachment",
    "AttachmentDeps",
    "AttachmentUnavailable",
    "AuditEntry",
    "AuditPort",
    "Block",
    "BlockKind",
    "CheckedName",
    "Chunk",
    "ChunkStorePort",
    "ClaimLost",
    "Concern",
    "DetectedType",
    "DocBlock",
    "DocIR",
    "DocKind",
    "DocPage",
    "DocTable",
    "DocumentMeta",
    "EmbedPort",
    "Embedding",
    "ExtractorPort",
    "ExtractorRegistry",
    "ExtractorRun",
    "ExtractorUnavailable",
    "FailureReason",
    "FailureRecord",
    "HeldStorePort",
    "HeldTable",
    "IngestionDeps",
    "IngestionError",
    "IngestionJob",
    "IntakePolicy",
    "IntakeReport",
    "JobState",
    "JobStorePort",
    "LadderResult",
    "MaskBlock",
    "MaskPort",
    "MaskedDocument",
    "ObjectNotReady",
    "ObjectStorePort",
    "OcrDeps",
    "OcrPage",
    "OcrPort",
    "OcrRegion",
    "OcrReplyError",
    "OcrUnavailable",
    "OcrVerdict",
    "OfficePictureReader",
    "PageCounter",
    "PageFacts",
    "PageImage",
    "PageRenderPort",
    "PageRoute",
    "ParsedDocument",
    "PictureFormat",
    "PictureReadPort",
    "PictureRef",
    "Problem",
    "Profile",
    "ProfileSettings",
    "ReadKind",
    "ReadReport",
    "ReadReportPort",
    "RoutedParser",
    "Span",
    "StageObserver",
    "StoredChunk",
    "StoredMatch",
    "TableCheck",
    "TabularExtractor",
    "TextExtractor",
    "WireError",
    "WorkerMustStop",
    "XmlExtractor",
    "admit",
    "blocks_from_docir",
    "check_filename",
    "check_page_limit",
    "chunk_document",
    "cross_check_tables",
    "default_registry",
    "default_settings",
    "detect_type",
    "docir_blocks",
    "docir_from_parsed",
    "docir_from_wire",
    "docir_to_wire",
    "docling_extractor",
    "document_family",
    "document_from_wire",
    "document_to_wire",
    "failure_from_wire",
    "failure_to_wire",
    "generated_name",
    "idempotency_key",
    "ingest_object",
    "jpeg_size",
    "judge_page",
    "media_part_names",
    "numbers_in",
    "office_picture_reader",
    "parse_html_table",
    "parse_paddleocr_lines",
    "parse_paddleocr_vl",
    "pdf_page_renderer",
    "pdfium_extractor",
    "pptx_extractor",
    "read_attachment",
    "read_pages",
    "refine_container",
    "run_pending_job",
    "xlsx_extractor",
]
