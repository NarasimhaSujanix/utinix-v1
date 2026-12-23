"""XLSX and PPTX extraction, and the typed outcomes for Office files nothing can read.

Fixtures are built here with openpyxl and python-pptx; no binary file is committed.
"""

from __future__ import annotations

import io
import zipfile
import zlib
from typing import Any

import openpyxl
import pytest
from pptx import Presentation
from pptx.util import Inches

from utinix.lens.internal import detect
from utinix.lens.internal.detect import (
    OPC_PACKAGE_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
    DetectedType,
    check_office_container,
    detect_type,
    refine_container,
    zip_part_names,
    zip_read_failure,
)
from utinix.lens.internal.extractors import xlsx as xlsx_module
from utinix.lens.internal.extractors.pptx import PptxExtractor
from utinix.lens.internal.extractors.xlsx import XlsxExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta, ParsedDocument

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP = DetectedType(media_type="application/zip", source="magic")


def _xlsx(book: Any) -> ParsedDocument:
    out = io.BytesIO()
    book.save(out)
    return XlsxExtractor().parse(
        out.getvalue(), DocumentMeta(title="t", media_type=XLSX_MEDIA_TYPE)
    )


def _zip(parts: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return out.getvalue()


def _texts(document: ParsedDocument, kind: BlockKind = BlockKind.TABLE) -> list[str]:
    return [b.text for b in document.blocks if b.kind is kind]


def test_xlsx_sheets_empty_sheet_and_formulas() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Tariffs"
    sheet.append(["Category", "Units", "Rate", "Amount"])
    sheet.append(["Domestic", 100, 2.5, "=B2*C2"])
    book.create_sheet("Empty")
    contacts = book.create_sheet("Contacts")
    contacts.append(["Name", "Mobile"])
    contacts.append(["Helpdesk", "9876543210"])
    document = _xlsx(book)
    assert {b.path for b in document.blocks} == {("Tariffs",), ("Contacts",)}  # empty sheet skipped
    assert _texts(document, BlockKind.HEADING) == ["Tariffs", "Contacts"]
    # Never calculated by Excel: the formula text is kept, never evaluated.
    assert "Category: Domestic | Units: 100 | Rate: 2.5 | Amount: =B2*C2" in _texts(document)
    assert "Name: Helpdesk | Mobile: 9876543210" in _texts(document)


def test_xlsx_cached_formula_value_wins_over_formula_text() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Item", "Total"])
    sheet.append(["Poles", "=1+1"])
    out = io.BytesIO()
    book.save(out)
    # Rewrite the cell as Excel would after calculating it: formula plus a cached value.
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    parts["xl/worksheets/sheet1.xml"] = (
        parts["xl/worksheets/sheet1.xml"]
        .replace(b"<f>1+1</f><v></v>", b"<f>1+1</f><v>2</v>")
        .replace(b"<f>1+1</f><v />", b"<f>1+1</f><v>2</v>")
    )
    document = XlsxExtractor().parse(
        _zip(parts), DocumentMeta(title="t", media_type=XLSX_MEDIA_TYPE)
    )
    assert _texts(document) == ["Item: Poles | Total: 2"]


def test_xlsx_merged_header_names_every_column() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Tariff"
    sheet.append(["Category", "Energy charge", None])
    sheet.merge_cells("B1:C1")
    sheet.append(["LT-I", "3.10", "4.50"])
    assert "Category: LT-I | Energy charge: 3.10 | Energy charge (2): 4.50" in _texts(_xlsx(book))


def test_xlsx_group_header_stacks_its_sub_headers() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Category", "Energy charge", None])
    sheet.merge_cells("B1:C1")
    sheet.append([None, "0-50", "51-100"])
    sheet.append(["LT-I", "3.10", "4.50"])
    (line,) = _texts(_xlsx(book))
    assert (
        line
        == "Category: LT-I | Energy charge \u203a 0-50: 3.10 | Energy charge \u203a 51-100: 4.50"
    )


def test_xlsx_key_value_sheet_renders_as_label_value() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    for row in (("Consumer No:", "12345678"), ("Name", "Ramesh"), ("Units", 120)):
        sheet.append(row)
    assert _texts(_xlsx(book)) == ["Consumer No: 12345678", "Name: Ramesh", "Units: 120"]


def test_pptx_slides() -> None:
    def title(slide: Any, text: str) -> None:
        shape = slide.shapes.title
        assert shape is not None
        shape.text = text

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    title(slide, "Outage Plan")
    body: Any = slide.placeholders[1]
    body.text = "Planned outage on feeder 7 for maintenance work this week."
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    title(slide, "Contacts")
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Officer", "Phone"
    table.cell(1, 0).text, table.cell(1, 1).text = "Lineman", "9876543210"
    out = io.BytesIO()
    deck.save(out)
    document = PptxExtractor().parse(
        out.getvalue(), DocumentMeta(title="t", media_type=PPTX_MEDIA_TYPE)
    )
    assert document.meta.page_count == 2
    assert [(b.kind, b.page, b.path) for b in document.blocks][:2] == [
        (BlockKind.HEADING, 1, ("Outage Plan",)),
        (BlockKind.PARAGRAPH, 1, ("Outage Plan",)),
    ]
    assert "Officer: Lineman | Phone: 9876543210" in _texts(document)
    assert {b.page for b in document.blocks} == {1, 2}


@pytest.mark.parametrize(
    ("extractor", "media"),
    [(XlsxExtractor(), XLSX_MEDIA_TYPE), (PptxExtractor(), PPTX_MEDIA_TYPE)],
)
@pytest.mark.parametrize(
    "payload",
    [
        b"PK\x03\x04" + b"junk" * 40,
        _zip({"[Content_Types].xml": b"<x/>"}),
        _zip(
            {
                "[Content_Types].xml": b"<not-xml",
                "xl/workbook.xml": b"<x",
                "ppt/presentation.xml": b"<x",
            }
        ),
        b"",
    ],
)
def test_office_corrupt_is_typed(extractor: Any, media: str, payload: bytes) -> None:
    with pytest.raises(IngestionError) as caught:
        extractor.parse(payload, DocumentMeta(title="t", media_type=media))
    assert caught.value.reason is FailureReason.CORRUPT
    assert caught.value.detail_code in {"xlsx_invalid", "pptx_invalid"}


@pytest.mark.parametrize("extractor", [XlsxExtractor(), PptxExtractor()])
def test_password_protected_office_file_is_encrypted(extractor: Any) -> None:
    ole = _OLE + b"\x00" * 200 + "EncryptedPackage".encode("utf-16-le") + b"\x00" * 200
    with pytest.raises(IngestionError) as caught:
        extractor.parse(ole, DocumentMeta(title="t", media_type=XLSX_MEDIA_TYPE))
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.ENCRYPTED,
        "office_encrypted",
    )
    detected = detect_type(ole, "locked.docx")
    assert detected.media_type == detect.OLE_MEDIA_TYPE  # the signature beats the extension
    with pytest.raises(IngestionError) as typed:
        check_office_container(ole, detected.media_type)
    assert typed.value.reason is FailureReason.ENCRYPTED


def test_legacy_ole_without_an_encrypted_stream_is_not_called_encrypted() -> None:
    check_office_container(_OLE + b"\x00" * 600, detect.OLE_MEDIA_TYPE)


@pytest.mark.parametrize(
    "parts",
    [
        {"xl/workbook.bin": b"\x83\x01\x00" * 50, "xl/worksheets/sheet1.bin": b"\x00\x01" * 100},
        {"FixedDocumentSequence.fdseq": b"<FixedDocumentSequence/>"},
        {"visio/document.xml": b"<VisioDocument/>"},
    ],
)
def test_unknown_ooxml_packages_are_not_expanded_as_archives(parts: dict[str, bytes]) -> None:
    package = _zip({"[Content_Types].xml": b"<Types/>", "docProps/core.xml": b"<c/>", **parts})
    refined = refine_container(package, _ZIP)
    assert refined == DetectedType(media_type=OPC_PACKAGE_MEDIA_TYPE, source="content")
    with pytest.raises(IngestionError) as caught:
        check_office_container(package, refined.media_type)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.UNSUPPORTED_TYPE,
        "ooxml_variant",
    )


def test_a_plain_zip_without_content_types_is_still_a_zip() -> None:
    assert refine_container(_zip({"a.txt": b"x"}), _ZIP) == _ZIP


def test_zip_bomb_is_refused_before_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["a", "b"])
    out = io.BytesIO()
    book.save(out)
    monkeypatch.setattr(xlsx_module, "MAX_UNPACKED_BYTES", 100)
    with pytest.raises(IngestionError) as caught:
        XlsxExtractor().parse(out.getvalue(), DocumentMeta(title="t", media_type=XLSX_MEDIA_TYPE))
    assert caught.value.reason is FailureReason.TOO_LARGE


def test_entity_declarations_in_a_workbook_are_refused() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Name", "Note"])
    sheet.append(["Ravi", "seed"])
    out = io.BytesIO()
    book.save(out)
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    sheet_xml = parts["xl/worksheets/sheet1.xml"].replace(b"seed", b"&xxe;")
    parts["xl/worksheets/sheet1.xml"] = (
        b'<!DOCTYPE s [<!ENTITY xxe SYSTEM "file:///etc/hostname">]>' + sheet_xml
    )
    with pytest.raises(IngestionError) as caught:
        XlsxExtractor().parse(_zip(parts), DocumentMeta(title="t", media_type=XLSX_MEDIA_TYPE))
    assert caught.value.reason is FailureReason.CORRUPT
    assert "hostname" not in str(caught.value)


def test_a_sheet_claiming_a_million_rows_is_refused() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet["A1"] = "x"
    sheet["XFD1048576"] = "y"
    with pytest.raises(IngestionError) as caught:
        _xlsx(book)
    assert caught.value.reason is FailureReason.TOO_LARGE


def test_zip_part_names_lists_the_directory_without_inflating() -> None:
    package = _zip({"a.xml": b"x" * 10, "b/c.xml": b"y"})
    assert zip_part_names(package) == ["a.xml", "b/c.xml"]
    assert zip_part_names(b"not a zip") is None


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (RuntimeError("File 'a' is encrypted, password required for extraction"), "encrypted"),
        (RuntimeError("File 'a' is encrypted"), "encrypted"),
        (RuntimeError("something else"), "corrupt"),
        (NotImplementedError("compression type 99 (aes)"), "corrupt"),
        (zlib.error("Error -3 while decompressing data: invalid block type"), "corrupt"),
    ],
)
def test_zip_read_failures_map_to_typed_reasons(error: Exception, reason: str) -> None:
    failure = zip_read_failure(error, "x_invalid")
    assert failure.reason.value == reason
    assert failure.detail_code in {"x_invalid", "office_encrypted"}
    assert str(error) not in str(failure)  # I-1: nothing from the library message is carried
