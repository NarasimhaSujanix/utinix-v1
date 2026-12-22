# pypdfium2 ships no usable type information (see pdf_facts.py).
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
from __future__ import annotations

import pytest

pytest.importorskip("pypdfium2")

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.internal.extractors import pdf_facts
from utinix.lens.internal.extractors.pdf_facts import count_pdf_pages, pdf_page_facts
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import DocumentMeta, PageFacts, ParsedDocument
from utinix.lens.internal.quality import check_text_layer

pytestmark = pytest.mark.parsers

_TEXT = "The quarterly tariff order applies from the first of April"


def _document(pages: tuple[PageFacts, ...]) -> ParsedDocument:
    return ParsedDocument(meta=DocumentMeta(title="", media_type="application/pdf"), pages=pages)


def test_text_page_has_chars_and_no_images() -> None:
    (facts,) = pdf_page_facts(minimal_pdf([_TEXT]))
    assert facts.page == 1
    assert facts.text_chars == len(_TEXT.replace(" ", ""))
    assert facts.image_coverage == 0.0


def test_image_page_is_fully_covered() -> None:
    (facts,) = pdf_page_facts(minimal_pdf([None]))
    assert facts.text_chars == 0
    assert facts.image_coverage > 0.95


def test_part_scanned_pdf_flags_one_page() -> None:
    facts = pdf_page_facts(minimal_pdf([_TEXT, None, _TEXT]))
    assert [f.page for f in facts] == [1, 2, 3]
    with pytest.raises(IngestionError) as info:
        check_text_layer(_document(facts))
    assert info.value.reason is FailureReason.EXTRACTION_FAILED
    assert info.value.detail_code == "needs_ocr"


def test_all_scanned_pdf_is_no_text_layer() -> None:
    facts = pdf_page_facts(minimal_pdf([None, None]))
    with pytest.raises(IngestionError) as info:
        check_text_layer(_document(facts))
    assert info.value.reason is FailureReason.EMPTY_DOCUMENT
    assert info.value.detail_code == "no_text_layer"


def test_count_pdf_pages() -> None:
    assert count_pdf_pages(minimal_pdf([_TEXT, None, _TEXT, _TEXT])) == 4


def test_garbage_bytes_are_corrupt() -> None:
    for call in (pdf_page_facts, count_pdf_pages):
        with pytest.raises(IngestionError) as info:
            call(b"not a pdf at all")
        assert info.value.reason is FailureReason.CORRUPT
        assert info.value.detail_code == "pdf_open_failed"


def test_password_error_is_encrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(_payload: bytes) -> pdfium.PdfDocument:
        raise pdfium.PdfiumError("secret-text", err_code=pdfium_raw.FPDF_ERR_PASSWORD)

    monkeypatch.setattr(pdf_facts.pdfium, "PdfDocument", locked)
    for call in (pdf_page_facts, count_pdf_pages):
        with pytest.raises(IngestionError) as info:
            call(b"%PDF-1.4")
        assert info.value.reason is FailureReason.ENCRYPTED
        assert info.value.detail_code == "pdf_encrypted"
        assert "secret-text" not in str(info.value)


def _locked(pdf: bytes) -> bytes:
    """`pdf` with a Standard security handler whose user password is not empty."""
    encrypt = (
        b"/Encrypt << /Filter /Standard /V 1 /R 2 /Length 40 /P -4"
        b" /O <" + b"11" * 32 + b"> /U <" + b"22" * 32 + b"> >>"
        b" /ID [<" + b"33" * 16 + b"> <" + b"33" * 16 + b">]"
    )
    return pdf.replace(b"/Root 1 0 R >>", b"/Root 1 0 R " + encrypt + b" >>")


def test_real_encrypted_pdf_is_encrypted() -> None:
    for call in (pdf_page_facts, count_pdf_pages):
        with pytest.raises(IngestionError) as info:
            call(_locked(minimal_pdf([_TEXT])))
        assert info.value.reason is FailureReason.ENCRYPTED
        assert info.value.detail_code == "pdf_encrypted"


def test_page_error_after_open_is_corrupt_without_its_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_page: pdfium.PdfPage) -> int:
        raise pdfium.PdfiumError("secret-text")

    monkeypatch.setattr(pdf_facts, "_text_chars", broken)
    with pytest.raises(IngestionError) as info:
        pdf_page_facts(minimal_pdf([_TEXT]))
    assert info.value.reason is FailureReason.CORRUPT
    assert info.value.detail_code == "pdf_open_failed"
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__
    assert "secret-text" not in str(info.value)


def test_image_inside_a_form_xobject_counts_toward_coverage() -> None:
    (facts,) = pdf_page_facts(minimal_pdf([None], image_in_form=True))
    assert facts.text_chars == 0
    assert facts.image_coverage > 0.95
