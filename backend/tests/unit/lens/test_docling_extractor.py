"""The Docling extractor's own logic, with a fake converter: no Docling pipeline, no weights."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

pytest.importorskip("docling")

from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import (
    ConvertPipelineOptions,
    PdfPipelineOptions,
    TableFormerMode,
)
from docling.exceptions import ConversionError
from docling_core.types.doc.base import BoundingBox, Size
from docling_core.types.doc.common.reference import ProvenanceItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.labels import DocItemLabel
from docling_core.types.io import DocumentStream

from tests.unit.lens.office_builder import minimal_docx, minimal_pptx
from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.internal.detect import DOCX_MEDIA_TYPE, PDF_MEDIA_TYPE, PPTX_MEDIA_TYPE
from utinix.lens.internal.extractors.docling import DoclingExtractor, build_converter
from utinix.lens.internal.extractors.pdf_facts import pdf_page_facts
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import DocumentMeta
from utinix.lens.ports import NamedExtractor

PDF = DocumentMeta(title="", media_type=PDF_MEDIA_TYPE)
DOCX = DocumentMeta(title="", media_type=DOCX_MEDIA_TYPE)
PPTX = DocumentMeta(title="", media_type=PPTX_MEDIA_TYPE)
_TEXT = "3 Leave rules apply to every permanent employee of the board"


@dataclass
class _Result:
    status: ConversionStatus
    document: DoclingDocument


@dataclass
class _FakeConverter:
    status: ConversionStatus = ConversionStatus.SUCCESS
    document: DoclingDocument = field(default_factory=lambda: DoclingDocument(name="t"))
    error: Exception | None = None
    sources: list[tuple[str, bytes]] = field(default_factory=list[tuple[str, bytes]])
    initialized: list[InputFormat] = field(default_factory=list[InputFormat])

    def convert(self, source: DocumentStream, *, raises_on_error: bool) -> _Result:
        assert raises_on_error is False
        self.sources.append((source.name, source.stream.getvalue()))
        if self.error is not None:
            raise self.error
        return _Result(self.status, self.document)

    def initialize_pipeline(self, fmt: InputFormat, /) -> None:
        self.initialized.append(fmt)


def _extractor(converter: _FakeConverter, **kwargs: int) -> DoclingExtractor:
    return DoclingExtractor(Path("unused"), converter=converter, **kwargs)


def _failure(extractor: DoclingExtractor, payload: bytes, meta: DocumentMeta) -> IngestionError:
    with pytest.raises(IngestionError) as info:
        extractor.parse(payload, meta)
    return info.value


def test_claims_pdf_docx_and_pptx() -> None:
    assert _extractor(_FakeConverter()).media_types == {
        PDF_MEDIA_TYPE,
        DOCX_MEDIA_TYPE,
        PPTX_MEDIA_TYPE,
    }


def test_names_its_parser_for_telemetry() -> None:
    extractor = _extractor(_FakeConverter())
    assert isinstance(extractor, NamedExtractor)
    assert extractor.parser_name == "docling"


def test_unclaimed_type_is_unsupported() -> None:
    converter = _FakeConverter()
    meta = DocumentMeta(title="", media_type="text/plain")
    error = _failure(_extractor(converter), b"text", meta)
    assert error.reason is FailureReason.UNSUPPORTED_TYPE
    assert error.detail_code == "docling_media_type"
    assert converter.sources == []


def test_over_byte_cap_is_too_large() -> None:
    converter = _FakeConverter()
    error = _failure(_extractor(converter, max_bytes=10), b"x" * 11, DOCX)
    assert (error.reason, error.detail_code) == (FailureReason.TOO_LARGE, "byte_cap_exceeded")
    assert converter.sources == []


def test_partial_conversion_is_docling_partial() -> None:
    converter = _FakeConverter(status=ConversionStatus.PARTIAL_SUCCESS)
    error = _failure(_extractor(converter), minimal_docx([("", _TEXT)]), DOCX)
    assert (error.reason, error.detail_code) == (FailureReason.EXTRACTION_FAILED, "docling_partial")


@pytest.mark.parametrize(
    "converter",
    [
        _FakeConverter(status=ConversionStatus.FAILURE),
        _FakeConverter(status=ConversionStatus.SKIPPED),
        _FakeConverter(error=ConversionError("secret-text")),
    ],
)
def test_failed_conversion_is_corrupt(converter: _FakeConverter) -> None:
    error = _failure(_extractor(converter), minimal_pdf([_TEXT]), PDF)
    assert (error.reason, error.detail_code) == (FailureReason.CORRUPT, "docling_failed")
    assert error.__cause__ is None
    assert "secret-text" not in str(error)


def test_scanned_pdf_refused_before_conversion() -> None:
    converter = _FakeConverter()
    error = _failure(_extractor(converter), minimal_pdf([None, None]), PDF)
    assert (error.reason, error.detail_code) == (FailureReason.EMPTY_DOCUMENT, "no_text_layer")
    assert converter.sources == []


def test_stream_name_is_constant_not_filename() -> None:
    converter = _FakeConverter()
    extractor = _extractor(converter)
    pdf, docx, pptx = minimal_pdf([_TEXT]), minimal_docx([("", _TEXT)]), minimal_pptx([_TEXT])
    for payload, meta in ((pdf, PDF), (docx, DOCX), (pptx, PPTX)):
        extractor.parse(payload, meta)
    assert converter.sources == [("upload.pdf", pdf), ("upload.docx", docx), ("upload.pptx", pptx)]


def test_pdf_success_maps_blocks_and_keeps_page_facts() -> None:
    document = DoclingDocument(name="t")
    document.add_page(page_no=1, size=Size(width=200, height=200))
    prov = ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=0, r=1, b=1), charspan=(0, 1))
    document.add_text(label=DocItemLabel.TEXT, text=_TEXT, prov=prov)
    payload = minimal_pdf([_TEXT])

    parsed = _extractor(_FakeConverter(document=document)).parse(payload, PDF)

    assert [(block.text, block.page) for block in parsed.blocks] == [(_TEXT, 1)]
    assert parsed.pages == pdf_page_facts(payload)
    assert parsed.meta.page_count == 1


def test_pptx_slide_count() -> None:
    extractor = _extractor(_FakeConverter())
    assert extractor.count_pages(minimal_pptx(["a", "b", "c"]), PPTX) == 3
    assert extractor.count_pages(minimal_pdf([_TEXT, None]), PDF) == 2
    assert extractor.count_pages(minimal_docx([("", _TEXT)]), DOCX) is None


def test_unreadable_pptx_cannot_be_counted() -> None:
    with pytest.raises(IngestionError) as info:
        _extractor(_FakeConverter()).count_pages(b"PK\x03\x04 not a zip", PPTX)
    assert info.value.reason is FailureReason.CORRUPT
    assert info.value.detail_code == "pptx_open_failed"


def test_initialize_pipeline_loads_every_format() -> None:
    converter = _FakeConverter()
    _extractor(converter).initialize_pipeline()
    assert converter.initialized == [InputFormat.PDF, InputFormat.DOCX, InputFormat.PPTX]


def test_pipeline_options_turn_ocr_off_and_read_weights_from_artifacts(tmp_path: Path) -> None:
    converter = build_converter(tmp_path)
    assert set(converter.allowed_formats) == {InputFormat.PDF, InputFormat.DOCX, InputFormat.PPTX}
    options = converter.format_to_options[InputFormat.PDF].pipeline_options
    assert isinstance(options, PdfPipelineOptions)
    assert options.do_ocr is False
    assert options.do_table_structure is True
    assert options.generate_page_images is False
    assert options.generate_picture_images is False
    assert options.enable_remote_services is False
    assert options.allow_external_plugins is False
    assert options.artifacts_path == tmp_path
    assert getattr(options.table_structure_options, "mode", None) is TableFormerMode.ACCURATE


def test_office_pipeline_options_pin_every_model_off(tmp_path: Path) -> None:
    converter = build_converter(tmp_path)
    for fmt in (InputFormat.DOCX, InputFormat.PPTX):
        options = converter.format_to_options[fmt].pipeline_options
        assert isinstance(options, ConvertPipelineOptions)
        assert not isinstance(options, PdfPipelineOptions)
        assert options.do_picture_classification is False
        assert options.do_picture_description is False
        assert options.do_chart_extraction is False
        assert options.do_media_conversion is False
        assert options.enable_remote_services is False
        assert options.allow_external_plugins is False
        assert options.artifacts_path == tmp_path


def test_api_module_does_not_import_docling() -> None:
    code = (
        "import sys, utinix.lens.api; "
        "sys.stdout.write(' '.join(sorted({name.split('.')[0] for name in sys.modules})))"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell, no external input
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    loaded = set(result.stdout.split())
    assert "utinix" in loaded
    assert loaded.isdisjoint({"docling", "docling_core", "pypdfium2", "torch"})
