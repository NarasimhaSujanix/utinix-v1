"""PDF, DOCX and PPTX through Docling, OCR off.

This module loads torch and the layout and TableFormer models, so it runs only in the worker's
sandboxed parser child (ADR 0031); the API process never imports it. The weights are read from
`artifacts_path` and never downloaded: OCR is switched off explicitly, because Docling turns it
on by default and its OCR engine fetches models on first use.

A PDF's page facts are measured before conversion, so a scanned PDF is refused in milliseconds
instead of after minutes of layout inference. Docling sees the payload under a constant name,
never the uploaded filename, because it logs that name (I-1).
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Final, Protocol

from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import (
    ConvertPipelineOptions,
    PdfPipelineOptions,
    TableFormerMode,
    TableStructureOptions,
)
from docling.document_converter import (
    DocumentConverter,
    PdfFormatOption,
    PowerpointFormatOption,
    WordFormatOption,
)
from docling.exceptions import ConversionError, SecurityError
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.io import DocumentStream

from utinix.lens.internal.detect import (
    DOCLING_MEDIA_TYPES,
    DOCLING_SUFFIXES,
    PDF_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
)
from utinix.lens.internal.extractors.docling_map import docling_to_parsed
from utinix.lens.internal.extractors.pdf_facts import count_pdf_pages, pdf_page_facts
from utinix.lens.internal.extractors.text import DEFAULT_MAX_BYTES
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import DocumentMeta, PageFacts, ParsedDocument
from utinix.lens.internal.quality import check_text_layer

_FORMATS: Final = (InputFormat.PDF, InputFormat.DOCX, InputFormat.PPTX)
_SLIDE_PART: Final = re.compile(r"ppt/slides/slide\d+\.xml")


class ConversionLike(Protocol):
    """The part of Docling's `ConversionResult` the extractor reads."""

    @property
    def status(self) -> ConversionStatus: ...

    @property
    def document(self) -> DoclingDocument: ...


class ConverterLike(Protocol):
    """The part of Docling's `DocumentConverter` the extractor calls; tests pass a fake."""

    def convert(self, source: DocumentStream, *, raises_on_error: bool) -> ConversionLike: ...

    def initialize_pipeline(self, fmt: InputFormat, /) -> None: ...


def pdf_pipeline_options(artifacts_path: Path) -> PdfPipelineOptions:
    """PDF options: OCR off, accurate tables, no images, weights only from `artifacts_path`."""
    return PdfPipelineOptions(
        do_ocr=False,
        do_table_structure=True,
        table_structure_options=TableStructureOptions(mode=TableFormerMode.ACCURATE),
        generate_page_images=False,
        generate_picture_images=False,
        enable_remote_services=False,
        allow_external_plugins=False,
        artifacts_path=artifacts_path,
    )


def office_pipeline_options(artifacts_path: Path) -> ConvertPipelineOptions:
    """DOCX and PPTX options: no picture, chart or media models, nothing remote.

    Pinned rather than left to Docling's defaults, so an upgrade that turns an enrichment on
    cannot make the office path load, or fetch, a model.
    """
    return ConvertPipelineOptions(
        do_picture_classification=False,
        do_picture_description=False,
        do_chart_extraction=False,
        do_media_conversion=False,
        enable_remote_services=False,
        allow_external_plugins=False,
        artifacts_path=artifacts_path,
    )


def build_converter(artifacts_path: Path) -> DocumentConverter:
    """A converter for exactly PDF, DOCX and PPTX. Models load lazily, or on initialize."""
    office = office_pipeline_options(artifacts_path)
    return DocumentConverter(
        allowed_formats=list(_FORMATS),
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_pipeline_options(artifacts_path)),
            InputFormat.DOCX: WordFormatOption(pipeline_options=office),
            InputFormat.PPTX: PowerpointFormatOption(pipeline_options=office),
        },
    )


def _count_slides(payload: bytes) -> int:
    # Only the central directory is read. Detection has already bounded its size.
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, ValueError, EOFError):
        raise IngestionError(FailureReason.CORRUPT, "pptx_open_failed") from None
    return sum(1 for name in names if _SLIDE_PART.fullmatch(name))


class DoclingExtractor:
    """Parses PDF, DOCX and PPTX into clause-structured blocks, refusing scanned PDFs early."""

    def __init__(
        self,
        artifacts_path: Path,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        converter: ConverterLike | None = None,
    ) -> None:
        self._max_bytes = max_bytes
        # Built once per instance: a converter caches its initialised pipelines and models.
        self._converter: ConverterLike = (
            converter if converter is not None else build_converter(artifacts_path)
        )

    @property
    def media_types(self) -> frozenset[str]:
        return DOCLING_MEDIA_TYPES

    @property
    def parser_name(self) -> str:
        return "docling"

    def initialize_pipeline(self) -> None:
        """Load every format's pipeline now, so the first document does not pay for it."""
        for fmt in _FORMATS:
            self._converter.initialize_pipeline(fmt)

    def count_pages(self, payload: bytes, meta: DocumentMeta) -> int | None:
        """PDF pages or PPTX slides, for the parse deadline; None when unknown (DOCX)."""
        if len(payload) > self._max_bytes:
            return None  # `parse` refuses it before any work
        if meta.media_type == PDF_MEDIA_TYPE:
            return count_pdf_pages(payload)
        if meta.media_type == PPTX_MEDIA_TYPE:
            return _count_slides(payload)
        return None

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        if len(payload) > self._max_bytes:
            raise IngestionError(FailureReason.TOO_LARGE, "byte_cap_exceeded")
        suffix = DOCLING_SUFFIXES.get(meta.media_type)
        if suffix is None:
            raise IngestionError(FailureReason.UNSUPPORTED_TYPE, "docling_media_type")
        facts: tuple[PageFacts, ...] = ()
        if meta.media_type == PDF_MEDIA_TYPE:
            facts = pdf_page_facts(payload)
            check_text_layer(ParsedDocument(meta=meta, pages=facts))

        source = DocumentStream(name="upload" + suffix, stream=io.BytesIO(payload))
        try:
            result = self._converter.convert(source, raises_on_error=False)
        except (ConversionError, SecurityError):
            # Docling's messages can quote the document or its parts (I-1).
            raise IngestionError(FailureReason.CORRUPT, "docling_failed") from None
        if result.status is ConversionStatus.PARTIAL_SUCCESS:
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "docling_partial")
        if result.status is not ConversionStatus.SUCCESS:
            raise IngestionError(FailureReason.CORRUPT, "docling_failed")
        return replace(docling_to_parsed(result.document, meta), pages=facts)
