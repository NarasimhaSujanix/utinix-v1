"""Real Docling on generated documents. Needs the parsers extra and `make docling-weights`."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("docling")

from tests.unit.lens.office_builder import minimal_docx, minimal_pptx
from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.api import (
    BlockKind,
    DocumentMeta,
    ExtractorPort,
    FailureReason,
    IngestionError,
    docling_extractor,
)
from utinix.lens.internal.detect import DOCX_MEDIA_TYPE, PDF_MEDIA_TYPE, PPTX_MEDIA_TYPE
from utinix.lens.internal.extractors.pdf_facts import pdf_page_facts

pytestmark = [
    pytest.mark.parsers,
    pytest.mark.skipif(
        not os.environ.get("UTINIX_DOCLING_ARTIFACTS"),
        reason="UTINIX_DOCLING_ARTIFACTS is unset; run `make docling-weights`",
    ),
]

PDF = DocumentMeta(title="", media_type=PDF_MEDIA_TYPE)
_LEAVE = "3 Leave rules apply to every permanent employee of the board"


@pytest.fixture(scope="module")
def extractor() -> ExtractorPort:
    return docling_extractor(os.environ["UTINIX_DOCLING_ARTIFACTS"])


def test_text_pdf_has_clauses_and_pages(extractor: ExtractorPort) -> None:
    # Short lines: the generated pages are 200 pt wide, and Docling drops text past the edge.
    payload = minimal_pdf(["3 Leave", "3.2 Carry over"])
    parsed = extractor.parse(payload, PDF)
    assert [(block.text, block.page) for block in parsed.blocks] == [
        ("3 Leave", 1),
        ("3.2 Carry over", 2),
    ]
    assert parsed.pages == pdf_page_facts(payload)
    assert parsed.meta.page_count == 2


def test_part_scanned_pdf_needs_ocr(extractor: ExtractorPort) -> None:
    with pytest.raises(IngestionError) as info:
        extractor.parse(minimal_pdf([_LEAVE, None, _LEAVE]), PDF)
    assert info.value.reason is FailureReason.EXTRACTION_FAILED
    assert info.value.detail_code == "needs_ocr"


def test_docx_headings_and_table_rows(extractor: ExtractorPort) -> None:
    payload = minimal_docx(
        [("Heading1", "3 Leave"), ("Heading2", "3.2 Carry over"), ("", "Thirty days a year.")],
        table=[["Grade", "Days"], ["A", "30"]],
    )
    parsed = extractor.parse(payload, DocumentMeta(title="", media_type=DOCX_MEDIA_TYPE))
    kinds = [(block.kind, block.text, block.path) for block in parsed.blocks]
    path = ("3 Leave", "3.2 Carry over")
    assert kinds == [
        (BlockKind.HEADING, "3 Leave", ("3 Leave",)),
        (BlockKind.HEADING, "3.2 Carry over", path),
        (BlockKind.PARAGRAPH, "Thirty days a year.", path),
        (BlockKind.TABLE, "Grade: A | Days: 30", path),
    ]
    assert parsed.pages == ()


def test_pptx_slides_have_pages(extractor: ExtractorPort) -> None:
    payload = minimal_pptx(["Tariff order overview", "Revised rates from April"])
    parsed = extractor.parse(payload, DocumentMeta(title="", media_type=PPTX_MEDIA_TYPE))
    assert [(block.text, block.page) for block in parsed.blocks] == [
        ("Tariff order overview", 1),
        ("Revised rates from April", 2),
    ]
    assert parsed.meta.page_count == 2
