"""Masking a document's blocks together, keeping each block (#93, I-6).

Ported from the hybrid pipeline's tests, with Shield's masks (``XXXX XXXX 0124``) in place of
``[REDACTED]``. All numbers are synthetic; the Aadhaar value is a Verhoeff-valid test number.
"""

from __future__ import annotations

import re

import pytest

from utinix.shield.api import mask_document_blocks
from utinix.shield.ports import DocumentBlock, IdentifierKind

K = IdentifierKind
CON, SVC = "12345678", "KA1234567"
LEAK = re.compile(r"2345|6789|98765|43210")  # Shield shows the last four digits of a mask


def test_identifier_split_across_blocks_keeps_structure() -> None:
    blocks = (
        DocumentBlock("Holder", ("Holder",)),
        DocumentBlock("Aadhaar 2345 6789", ("Holder",)),
        DocumentBlock("0124 is on file", ("Holder",)),
    )
    report = mask_document_blocks(blocks)
    assert report.total == 1
    assert dict(report.counts) == {K.AADHAAR: 1}
    assert len(report.blocks) == 3  # same blocks, same order: the caller keeps pages and boxes
    assert [b.path for b in report.blocks] == [("Holder",)] * 3
    assert report.blocks[0].text == "Holder"
    assert report.blocks[1].text.startswith("Aadhaar ")
    assert report.blocks[2].text.endswith(" is on file")
    assert not re.search(r"2345|6789|0124", " ".join(b.text for b in report.blocks))


def test_a_span_inside_one_block_uses_the_shield_mask() -> None:
    report = mask_document_blocks((DocumentBlock("Aadhaar 2345 6789 0124 on file"),))
    assert report.blocks[0].text == "Aadhaar XXXX XXXX 0124 on file"


def test_identifier_split_across_html_cells() -> None:
    cells = ("Aadhaar of the holder: 2345 6789", "0124 recorded at the counter.")
    report = mask_document_blocks(tuple(DocumentBlock(c) for c in cells))
    text = " ".join(b.text for b in report.blocks)
    assert report.total == 1
    assert "6789" not in text
    assert "0124" not in text
    assert "recorded at the counter" in text


def test_heading_identifier_masked_in_breadcrumbs() -> None:
    path = ("File 9876543210",)
    report = mask_document_blocks(
        (DocumentBlock("File 9876543210", path), DocumentBlock("Body.", path))
    )
    masked = "File XXXXXX3210"
    assert report.blocks[0].text == masked
    assert all(b.path == (masked,) for b in report.blocks)


@pytest.mark.parametrize(
    ("crumb", "expected"),
    [
        (("consumers", CON), ("consumers", "XXXX5678")),
        (("bills", SVC, "2024-25"), ("bills", "XXXXX4567", "2024-25")),
        (("Tariff Order 2024-25", "3.2.1", "FY2024"), ("Tariff Order 2024-25", "3.2.1", "FY2024")),
    ],
)
def test_identifier_shaped_crumb_segments_are_masked(
    crumb: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    report = mask_document_blocks((DocumentBlock("Units consumed 120 in April.", crumb),))
    assert report.blocks[0].path == expected
    assert report.blocks[0].text == "Units consumed 120 in April."


def test_flattened_table_rows_and_pdf_line_breaks_leak_nothing() -> None:
    for n in range(1, 6):  # the reviewer's rows: the Aadhaar and the mobile header far away
        row = f"{n} Ramesh Kumar H.No 400{n} 2345 6789 0124 98765 43210"
        masked = mask_document_blocks((DocumentBlock(row),)).blocks[0].text
        assert not LEAK.search(masked), masked
    blocks = (  # a number split across two blocks: PDF lines, HTML cells
        DocumentBlock("Applicant Ramesh, plot 4521"),
        DocumentBlock("2345 6789 0124 Hyderabad 500001"),
        DocumentBlock("Mobile 98765"),
        DocumentBlock("43210 for alerts"),
    )
    report = mask_document_blocks(blocks)
    text = " ".join(b.text for b in report.blocks)
    assert report.total >= 2
    assert not LEAK.search(text), text
    assert report.blocks[0].text == "Applicant Ramesh, plot 4521"


def test_a_document_without_identifiers_comes_back_unchanged() -> None:
    blocks = (DocumentBlock("Tariff for 2024-25", ("Order",)), DocumentBlock("Rs 4500 per kVA"))
    report = mask_document_blocks(blocks)
    assert report.blocks == blocks
    assert report.total == 0


def test_an_empty_document_masks_to_nothing() -> None:
    assert mask_document_blocks(()).blocks == ()
