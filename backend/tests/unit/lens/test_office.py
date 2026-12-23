"""XLSX and PPTX extraction, and the typed outcomes for Office files nothing can read.

Fixtures are built here with openpyxl and python-pptx; no binary file is committed.
"""

from __future__ import annotations

import io
import time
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
from utinix.lens.internal.extractors import pptx as pptx_module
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


def _patch_directory(package: bytes, name: str, offset: int, data: bytes) -> bytes:
    """Overwrite `data` at `offset` inside the central-directory record of member `name`."""
    out = bytearray(package)
    position = out.find(b"PK\x01\x02")
    while position >= 0:
        name_length = int.from_bytes(out[position + 28 : position + 30], "little")
        if bytes(out[position + 46 : position + 46 + name_length]) == name.encode():
            out[position + offset : position + offset + len(data)] = data
            return bytes(out)
        position = out.find(b"PK\x01\x02", position + 4)
    raise AssertionError(name)


def _encrypt_member(package: bytes, name: str) -> bytes:
    """Set the ZipCrypto "encrypted" flag on a member, as a password-protected zip does."""
    return _patch_directory(package, name, 8, b"\x01\x00")


def _unknown_method(package: bytes, name: str) -> bytes:
    """Declare compression method 99 (AES / unknown) for a member."""
    return _patch_directory(package, name, 10, (99).to_bytes(2, "little"))


def _corrupt_stream(package: bytes, name: str) -> bytes:
    """Overwrite the start of a member's deflate stream with an invalid block header."""
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        info = archive.getinfo(name)
    extra = int.from_bytes(package[info.header_offset + 28 : info.header_offset + 30], "little")
    start = info.header_offset + 30 + len(name.encode()) + extra
    return package[:start] + b"\xff" * 8 + package[start + 8 :]


def _under_declared(package: bytes, name: str) -> bytes:
    """Make the central directory claim a member is 10 bytes when it is really larger."""
    return _patch_directory(package, name, 24, (10).to_bytes(4, "little"))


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


def _book_parts(*rows: list[Any]) -> dict[str, bytes]:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _parse_xlsx(package: bytes) -> ParsedDocument:
    return XlsxExtractor().parse(package, DocumentMeta(title="t", media_type=XLSX_MEDIA_TYPE))


def _with_entity(xml: bytes, declaration: bytes) -> bytes:
    """Insert a DOCTYPE right after the XML declaration, where it is legal."""
    end = xml.index(b"?>") + 2 if xml.startswith(b"<?xml") else 0
    return xml[:end] + declaration + xml[end:]


def test_entity_declarations_in_a_sheet_are_refused() -> None:
    # defusedxml is what makes openpyxl refuse entities; it is a core dependency, and this test
    # fails loudly if it ever stops being installed.
    parts = _book_parts(["Name", "Note"], ["Ravi", "ok"])
    cell = (
        b'<row r="3"><c r="A3" t="inlineStr"><is><t>Row</t></is></c>'
        b'<c r="B3" t="inlineStr"><is><t>%s</t></is></c></row></sheetData>'
    )
    clean = dict(parts)
    clean["xl/worksheets/sheet1.xml"] = (
        parts["xl/worksheets/sheet1.xml"]
        .replace(b"</sheetData>", cell % b"&amp;")
        .replace(b'ref="A1:B2"', b'ref="A1:B3"')
    )
    assert "&" in "".join(_texts(_parse_xlsx(_zip(clean))))  # the control parses
    hostile = dict(parts)
    hostile["xl/worksheets/sheet1.xml"] = _with_entity(
        parts["xl/worksheets/sheet1.xml"]
        .replace(b"</sheetData>", cell % b"&xxe;")
        .replace(b'ref="A1:B2"', b'ref="A1:B3"'),
        b'<!DOCTYPE s [<!ENTITY xxe SYSTEM "file:///etc/hostname">]>',
    )
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(_zip(hostile))
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.CORRUPT,
        "xlsx_entity_declaration",
    )


def test_xlsx_zipcrypto_member_is_encrypted() -> None:
    package = _encrypt_member(_zip(_book_parts(["a", "b"])), "[Content_Types].xml")
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(package)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.ENCRYPTED,
        "office_encrypted",
    )


def test_xlsx_corrupt_deflate_stream_is_corrupt() -> None:
    parts = _book_parts(["a", "b"])
    parts["xl/worksheets/sheet1.xml"] += b" " * 2000  # long enough to hold the damage
    package = _corrupt_stream(_zip(parts), "xl/workbook.xml")
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(package)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.CORRUPT,
        "xlsx_invalid",
    )


def test_xlsx_unknown_compression_method_is_corrupt() -> None:
    package = _unknown_method(_zip(_book_parts(["a", "b"])), "xl/workbook.xml")
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(package)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.CORRUPT,
        "xlsx_invalid",
    )


def test_xlsx_member_that_under_declares_its_size_is_typed_not_read_unbounded() -> None:
    parts = _book_parts(["a", "b"], ["c", "d"])
    parts["xl/worksheets/sheet1.xml"] += b" " * 5000
    package = _under_declared(_zip(parts), "xl/worksheets/sheet1.xml")
    assert (declared := detect.declared_unpacked_size(package)) is not None
    assert declared < sum(len(v) for v in parts.values())  # the cap sees the lie
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(package)
    assert caught.value.reason is FailureReason.CORRUPT


def test_a_huge_merged_range_in_a_tiny_file_is_refused_quickly() -> None:
    parts = _book_parts(["x"])
    sheet = parts["xl/worksheets/sheet1.xml"]
    parts["xl/worksheets/sheet1.xml"] = sheet.replace(
        b"</sheetData>",
        b'</sheetData><mergeCells count="1"><mergeCell ref="A1:XFD1048576"/></mergeCells>',
    )
    package = _zip(parts)
    assert len(package) < 10_000
    started = time.monotonic()
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(package)
    assert time.monotonic() - started < 2
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.TOO_LARGE,
        "xlsx_merge_too_large",
    )


def test_the_cell_cap_covers_the_whole_workbook(monkeypatch: pytest.MonkeyPatch) -> None:
    book = openpyxl.Workbook()
    first = book.active
    assert first is not None
    for sheet in (first, book.create_sheet("B"), book.create_sheet("C")):
        for row in range(4):
            sheet.append([f"k{row}", "v"])  # 8 cells a sheet: under 20, but 24 in all
    monkeypatch.setattr(xlsx_module, "MAX_WORKBOOK_CELLS", 20)
    with pytest.raises(IngestionError) as caught:
        _xlsx(book)
    assert caught.value.reason is FailureReason.TOO_LARGE


def test_the_sheet_cap_is_checked_before_the_workbook_is_loaded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    book = openpyxl.Workbook()
    book.create_sheet("B")
    book.create_sheet("C")
    monkeypatch.setattr(xlsx_module, "_MAX_SHEETS", 2)

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("workbook was loaded")

    monkeypatch.setattr(xlsx_module.openpyxl, "load_workbook", refuse)
    with pytest.raises(IngestionError) as caught:
        _xlsx(book)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.TOO_LARGE,
        "xlsx_sheet_cap_exceeded",
    )


def test_very_hidden_sheets_are_skipped_and_hidden_ones_are_marked() -> None:
    book = openpyxl.Workbook()
    shown = book.active
    assert shown is not None
    shown.title = "Tariffs"
    shown.append(["Category", "Rate"])
    shown.append(["Domestic", 2.5])
    lookup = book.create_sheet("Lookup")
    lookup.append(["Code", "Name"])
    lookup.append(["D", "Domestic"])
    lookup.sheet_state = "hidden"
    secret = book.create_sheet("Scratch")
    secret.append(["Code", "Name"])
    secret.append(["S", "Withheld"])
    secret.sheet_state = "veryHidden"
    document = _xlsx(book)
    assert _texts(document, BlockKind.HEADING) == ["Tariffs", "Lookup (hidden)"]
    assert {b.path for b in document.blocks} == {("Tariffs",), ("Lookup (hidden)",)}
    assert not any("Withheld" in b.text for b in document.blocks)
    assert "Code: D | Name: Domestic" in _texts(document)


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


def _deck_parts(slides: int = 1) -> dict[str, bytes]:
    deck = Presentation()
    for number in range(slides):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        title = slide.shapes.title
        assert title is not None
        title.text = f"Slide {number + 1}"
    out = io.BytesIO()
    deck.save(out)
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _parse_pptx(package: bytes) -> ParsedDocument:
    return PptxExtractor().parse(package, DocumentMeta(title="t", media_type=PPTX_MEDIA_TYPE))


def _assert_typed(package: bytes, reason: FailureReason, detail: str) -> None:
    with pytest.raises(IngestionError) as caught:
        _parse_pptx(package)
    assert (caught.value.reason, caught.value.detail_code) == (reason, detail)


def test_pptx_unpacked_cap_is_well_below_the_xlsx_cap() -> None:
    assert pptx_module.MAX_UNPACKED_BYTES <= 64 * 1024 * 1024
    assert pptx_module.MAX_UNPACKED_BYTES < xlsx_module.MAX_UNPACKED_BYTES


def test_pptx_zip_bomb_is_refused_before_python_pptx_loads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("package was loaded")

    monkeypatch.setattr(pptx_module, "MAX_UNPACKED_BYTES", 100)
    monkeypatch.setattr(pptx_module, "Presentation", refuse)
    _assert_typed(_zip(_deck_parts()), FailureReason.TOO_LARGE, "pptx_unpacked_cap_exceeded")


def test_pptx_slide_cap_is_checked_from_the_directory_before_loading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("package was loaded")

    monkeypatch.setattr(pptx_module, "MAX_SLIDES", 2)
    monkeypatch.setattr(pptx_module, "Presentation", refuse)
    _assert_typed(_zip(_deck_parts(3)), FailureReason.TOO_LARGE, "pptx_slide_cap_exceeded")


def test_pptx_entity_declaration_referenced_in_a_slide_is_refused() -> None:
    parts = _deck_parts()
    slide = parts["ppt/slides/slide1.xml"]
    assert b"Slide 1" in slide
    declaration = b'<!DOCTYPE s [<!ENTITY xxe SYSTEM "file:///etc/hostname">]>'
    end = slide.index(b"?>") + 2 if slide.startswith(b"<?xml") else 0
    hostile = slide.replace(b"Slide 1", b"&xxe;")
    parts["ppt/slides/slide1.xml"] = hostile[:end] + declaration + hostile[end:]
    _assert_typed(_zip(parts), FailureReason.CORRUPT, "pptx_entity_declaration")


def test_pptx_zipcrypto_member_is_encrypted() -> None:
    package = _encrypt_member(_zip(_deck_parts()), "[Content_Types].xml")
    _assert_typed(package, FailureReason.ENCRYPTED, "office_encrypted")


def test_pptx_corrupt_deflate_stream_is_corrupt() -> None:
    package = _corrupt_stream(_zip(_deck_parts()), "[Content_Types].xml")
    _assert_typed(package, FailureReason.CORRUPT, "pptx_invalid")


def test_pptx_unknown_compression_method_is_corrupt() -> None:
    package = _unknown_method(_zip(_deck_parts()), "[Content_Types].xml")
    _assert_typed(package, FailureReason.CORRUPT, "pptx_invalid")


def test_pptx_member_that_under_declares_its_size_is_typed() -> None:
    package = _under_declared(_zip(_deck_parts()), "ppt/slides/slide1.xml")
    with pytest.raises(IngestionError) as caught:
        _parse_pptx(package)
    assert caught.value.reason is FailureReason.CORRUPT


def test_a_lying_dimension_tag_does_not_drop_rows() -> None:
    rows = [["Item", "Qty"]] + [[f"pole{n}", n] for n in range(49)]
    parts = _book_parts(*rows)
    assert b'ref="A1:B50"' in parts["xl/worksheets/sheet1.xml"]
    parts["xl/worksheets/sheet1.xml"] = parts["xl/worksheets/sheet1.xml"].replace(
        b'ref="A1:B50"', b'ref="A1:A2"'
    )
    package = _zip(parts)
    assert len(_texts(_parse_xlsx(package))) == 49  # full mode
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(xlsx_module, "_FULL_MODE_BYTES", 0)  # streamed (read-only) mode
        assert len(_texts(_parse_xlsx(package))) == 49


def test_a_streamed_sheet_larger_than_its_tag_still_hits_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parts = _book_parts(*([["a", "b"]] * 50))
    parts["xl/worksheets/sheet1.xml"] = parts["xl/worksheets/sheet1.xml"].replace(
        b'ref="A1:B50"', b'ref="A1:A2"'
    )
    monkeypatch.setattr(xlsx_module, "_FULL_MODE_BYTES", 0)
    monkeypatch.setattr(xlsx_module, "MAX_WORKBOOK_CELLS", 20)
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(_zip(parts))
    assert caught.value.reason is FailureReason.TOO_LARGE


def test_many_tiny_merges_are_refused_quickly() -> None:
    parts = _book_parts(["x"])
    merges = b"".join(b'<mergeCell ref="A%d:B%d"/>' % (n, n) for n in range(1, 50_001))
    parts["xl/worksheets/sheet1.xml"] = parts["xl/worksheets/sheet1.xml"].replace(
        b"</sheetData>", b'</sheetData><mergeCells count="50000">' + merges + b"</mergeCells>"
    )
    started = time.monotonic()
    with pytest.raises(IngestionError) as caught:
        _parse_xlsx(_zip(parts))
    assert time.monotonic() - started < 2
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.TOO_LARGE,
        "xlsx_too_many_merges",
    )


def test_cell_caps_are_one_million_a_sheet_and_two_million_a_workbook() -> None:
    assert xlsx_module.MAX_CELLS == 1_000_000
    assert xlsx_module.MAX_WORKBOOK_CELLS == 2_000_000
