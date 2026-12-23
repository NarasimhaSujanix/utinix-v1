"""The DOCX reader: Word content a naive reader drops, and Word's automatic numbering (KN-06).

Fixtures are built with python-docx, plus raw XML where it cannot express a feature (content
controls, tracked changes, text boxes, numbering definitions).
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from docx import Document
from docx.oxml import parse_xml

from utinix.lens.internal.extractors.docx import DocxExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta

_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _save(document: Any) -> bytes:
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _blocks(payload: bytes) -> list[Block]:
    return list(DocxExtractor().parse(payload, DocumentMeta("t.docx", _MIME)).blocks)


def _texts(payload: bytes) -> list[str]:
    return [b.text for b in _blocks(payload)]


def _xml(fragment: str) -> Any:
    return parse_xml(fragment.replace("<w:", "<w:", 1).replace(">", f" {_NS}>", 1))


def _run(text: str, tag: str = "w:t") -> str:
    return f"<w:r><{tag}>{text}</{tag}></w:r>"


def _level(ilvl: int, fmt: str, text: str) -> str:
    return (
        f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>'
        f'<w:lvlText w:val="{text}"/></w:lvl>'
    )


def _define_lists(document: Any, *abstracts: tuple[int, str]) -> None:
    """Each (id, levels xml) becomes abstractNum `id` and num `id` pointing at it."""
    numbering = document.part.numbering_part.element
    for number, levels in abstracts:
        numbering.insert(
            0,
            parse_xml(f'<w:abstractNum {_NS} w:abstractNumId="{number}">{levels}</w:abstractNum>'),
        )
        numbering.append(
            parse_xml(
                f'<w:num {_NS} w:numId="{number}"><w:abstractNumId w:val="{number}"/></w:num>'
            )
        )


def _number(paragraph: Any, num: int, ilvl: int) -> None:
    ppr = paragraph._p.get_or_add_pPr()  # python-docx exposes no public numPr
    ppr.append(
        parse_xml(f'<w:numPr {_NS}><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num}"/></w:numPr>')
    )


def _rich_docx() -> bytes:
    document: Any = Document()
    body = document.element.body
    control = _xml(
        "<w:sdt><w:sdtContent><w:p>"
        + _run("SDTMARK clause in a content control")
        + "</w:p></w:sdtContent></w:sdt>"
    )
    body.insert(len(body) - 1, control)
    tracked = document.add_paragraph("Base text ")
    tracked._p.append(
        _xml(f'<w:ins w:id="1" w:author="x">{_run("INSMARK inserted words")}</w:ins>')
    )
    tracked._p.append(
        _xml(f'<w:del w:id="2" w:author="x">{_run("DELMARK removed", "w:delText")}</w:del>')
    )
    outer = document.add_table(rows=2, cols=1)
    outer.rows[0].cells[0].text = "Outer"
    outer.rows[1].cells[0].add_table(rows=1, cols=1).rows[0].cells[0].text = "NESTMARK nested cell"
    anchor = document.add_paragraph("Anchor paragraph.")
    anchor._p.append(
        _xml(
            "<w:r><w:pict><w:txbxContent><w:p>"
            + _run("TXBXMARK in a text box")
            + "</w:p></w:txbxContent></w:pict></w:r>"
        )
    )
    return _save(document)


def test_docx_reader_keeps_content_controls_insertions_nested_tables_and_text_boxes() -> None:
    texts = _texts(_rich_docx())
    joined = "\n".join(texts)
    assert "SDTMARK clause in a content control" in texts
    assert "Base text INSMARK inserted words" in texts
    assert "DELMARK" not in joined
    assert "NESTMARK nested cell" in joined
    assert joined.count("TXBXMARK in a text box") == 1
    assert texts.index("Anchor paragraph.") < texts.index("TXBXMARK in a text box")


def test_docx_headings_clauses_tables_header_footer() -> None:
    document: Any = Document()
    document.sections[0].header.paragraphs[0].text = "HEADERMARK running header"
    document.sections[0].footer.paragraphs[0].text = "FOOTERMARK page footer"
    document.add_heading("Retail Supply Tariff Order", level=0)
    document.add_heading("3 Tariffs", level=1)
    document.add_heading("3.2 Domestic", level=1)  # one style: the clause number sets the depth
    document.add_heading("3.2.1 Slabs", level=1)
    document.add_paragraph("(a) The first slab covers fifty units.")
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Slab range"
    table.cell(0, 2).text = "Rate"
    for r, cells in enumerate((("0", "50", "1.45"), ("51", "100", "2.60")), start=1):
        for c, text in enumerate(cells):
            table.cell(r, c).text = text
    document.add_heading("Annexure A", level=1)
    document.add_paragraph("Annexure text.")
    blocks = _blocks(_save(document))
    joined = "\n".join(b.text for b in blocks)
    assert "HEADERMARK" not in joined
    assert "FOOTERMARK" not in joined
    crumbs = {b.path for b in blocks}
    assert ("Retail Supply Tariff Order", "3 Tariffs", "3.2 Domestic", "3.2.1 Slabs") in crumbs
    assert ("Retail Supply Tariff Order", "Annexure A") in crumbs
    assert "Slab range: 0 | Slab range (2): 50 | Rate: 1.45" in joined  # merged header repeated
    assert [b.kind for b in blocks if b.text.startswith("(a)")] == [BlockKind.PARAGRAPH]


def test_docx_and_xlsx_two_row_headers_are_combined() -> None:  # the DOCX half
    document: Any = Document()
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "Category"
    table.cell(0, 1).merge(table.cell(0, 2)).text = "Energy charge"
    for col, text in enumerate(("Slab", "0-50", "51-100")):
        table.cell(1, col).text = text
    for col, text in enumerate(("LT-I", "1.95", "3.10")):
        table.cell(2, col).text = text
    assert _texts(_save(document)) == [
        "Category \u203a Slab: LT-I | Energy charge \u203a 0-50: 1.95"
        " | Energy charge \u203a 51-100: 3.10"
    ]


def test_docx_auto_numbering_reaches_text_and_breadcrumbs() -> None:
    document: Any = Document()
    clauses = (
        _level(0, "decimal", "%1")
        + _level(1, "decimal", "%1.%2")
        + _level(2, "decimal", "%1.%2.%3")
        + _level(3, "lowerLetter", "(%4)")
    )
    _define_lists(document, (90, clauses), (91, _level(0, "upperLetter", "Annexure %1")))
    outline = (
        ("General", 1),
        ("Definitions", 1),
        ("Tariffs", 1),
        ("Agricultural", 2),
        ("Domestic", 2),
        ("Slabs", 3),
    )
    for title, level in outline:
        _number(document.add_heading(title, level), 90, level - 1)
    item = document.add_paragraph("Up to 50 units at the lowest rate.", style="List Paragraph")
    _number(item, 90, 3)
    _number(document.add_heading("Rates", 1), 91, 0)
    payload = _save(document)
    assert "Tariffs" in [
        p.text for p in Document(io.BytesIO(payload)).paragraphs
    ]  # python-docx drops them
    blocks = _blocks(payload)
    crumbs = {b.path for b in blocks}
    assert ("3 Tariffs", "3.2 Domestic", "3.2.1 Slabs") in crumbs
    assert ("3 Tariffs", "3.1 Agricultural") in crumbs
    assert ("Annexure A Rates",) in crumbs
    assert (BlockKind.LIST_ITEM, "(a) Up to 50 units at the lowest rate.") in {
        (b.kind, b.text) for b in blocks
    }


def test_deleted_table_cell_text_and_moved_from_text_never_appear() -> None:
    document: Any = Document()
    para = document.add_paragraph("Kept ")
    para._p.append(_xml(f'<w:moveFrom w:id="3" w:author="x">{_run("MOVEDMARK")}</w:moveFrom>'))
    para._p.append(_xml("<w:r><w:instrText>FIELDCODE</w:instrText></w:r>"))
    assert _texts(_save(document)) == ["Kept"]


def _with_part(name: str, data: bytes) -> bytes:
    source = _save(Document())
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as zin, zipfile.ZipFile(out, "w") as zout:
        for info in zin.infolist():
            zout.writestr(info.filename, data if info.filename == name else zin.read(info.filename))
    return out.getvalue()


def test_an_entity_declaration_is_refused_not_expanded() -> None:
    bomb = (
        b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "x">]><w:document '
        + _NS.encode()
        + b"><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>"
    )
    with pytest.raises(IngestionError) as info:
        _blocks(_with_part("word/document.xml", bomb))
    assert info.value.reason is FailureReason.CORRUPT


def test_an_inflating_numbering_part_is_capped_by_bytes_read_not_declared_size() -> None:
    huge = (
        b"<w:numbering " + _NS.encode() + b">" + b"<!-- -->" * (2 * 1024 * 1024) + b"</w:numbering>"
    )
    with pytest.raises(IngestionError) as info:
        _blocks(_with_part("word/numbering.xml", huge))
    assert info.value.reason is FailureReason.TOO_LARGE


def test_deeply_nested_tables_fail_typed() -> None:
    cell = f"<w:p>{_run('x')}</w:p>"
    for _ in range(40):
        cell = f"<w:tbl><w:tr><w:tc>{cell}</w:tc></w:tr></w:tbl>"
    body = f"<w:document {_NS}><w:body>{cell}<w:p/></w:body></w:document>"
    with pytest.raises(IngestionError) as info:
        _blocks(_with_part("word/document.xml", body.encode()))
    assert info.value.detail_code == "docx_too_deep"


# --- review fixes (E6b-fix): typed errors, nesting, tracked deletions, clause citations ---


def _raw_docx(body: str, numbering: str | None = None) -> bytes:
    """A docx whose document.xml is `body` (inside w:body), keeping the template's styles."""
    source = _save(Document())
    out = io.BytesIO()
    document = f"<w:document {_NS}><w:body>{body}</w:body></w:document>".encode()
    with (
        zipfile.ZipFile(io.BytesIO(source)) as zin,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                data = document
            elif info.filename == "word/numbering.xml" and numbering is not None:
                data = f"<w:numbering {_NS}>{numbering}</w:numbering>".encode()
            zout.writestr(info.filename, data)
    return out.getvalue()


def _decimal_list(num_id: int = 90) -> str:
    levels = _level(0, "decimal", "%1") + _level(1, "decimal", "%1.%2")
    return (
        f'<w:abstractNum w:abstractNumId="{num_id}">{levels}</w:abstractNum>'
        f'<w:num w:numId="{num_id}"><w:abstractNumId w:val="{num_id}"/></w:num>'
    )


def _item(text: str, ilvl: int = 0, *, ppr_extra: str = "", runs: str | None = None) -> str:
    body = _run(text) if runs is None else runs
    return (
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="90"/></w:numPr>'
        f"{ppr_extra}</w:pPr>{body}</w:p>"
    )


def _patched_zip(offset_local: int, offset_central: int, patch: bytes, *, mask: bool) -> bytes:
    """document.xml's local and central headers patched at the given offsets."""
    raw = bytearray(_save(Document()))
    for signature, offset in ((b"PK\x03\x04", offset_local), (b"PK\x01\x02", offset_central)):
        at = raw.find(signature)
        while at != -1:
            if mask:
                raw[at + offset] |= patch[0]
            else:
                raw[at + offset : at + offset + len(patch)] = patch
            at = raw.find(signature, at + 4)
    return bytes(raw)


def test_a_damaged_deflate_stream_is_typed_corrupt_not_zlib_error() -> None:
    source = _save(Document())
    with zipfile.ZipFile(io.BytesIO(source)) as zf:
        info = zf.getinfo("word/document.xml")
        assert info.compress_type == zipfile.ZIP_DEFLATED
        start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra or b"")
    raw = bytearray(source)
    raw[start : start + info.compress_size] = b"\xff" * info.compress_size
    with pytest.raises(IngestionError) as error:
        _blocks(bytes(raw))
    assert error.value.reason is FailureReason.CORRUPT
    assert error.value.detail_code == "docx_bad_member"


def test_an_encrypted_member_is_typed_encrypted_not_runtime_error() -> None:
    raw = _patched_zip(6, 8, b"\x01", mask=True)  # general-purpose bit 0: encrypted
    with pytest.raises(IngestionError) as error:
        _blocks(raw)
    assert error.value.reason is FailureReason.ENCRYPTED


def test_an_unsupported_compression_method_is_typed_corrupt() -> None:
    raw = _patched_zip(8, 10, b"\x62\x00", mask=False)  # method 98, no decompressor
    with pytest.raises(IngestionError) as error:
        _blocks(raw)
    assert error.value.reason is FailureReason.CORRUPT


@pytest.mark.parametrize("value", ["9" * 5000, "\u00b2", "-3", "1e3", ""])
def test_a_hostile_grid_span_never_raises_untyped(value: str) -> None:
    cell = f"<w:tc><w:tcPr><w:gridSpan w:val='{value}'/></w:tcPr><w:p>{_run('A')}</w:p></w:tc>"
    before = f"<w:trPr><w:gridBefore w:val='{value}'/></w:trPr>"
    table = f"<w:tbl><w:tr>{before}{cell}<w:tc><w:p>{_run('B')}</w:p></w:tc></w:tr></w:tbl>"
    texts = _texts(_raw_docx(table + "<w:p/>"))
    assert texts
    assert "A" in " ".join(texts)


def test_a_wide_grid_span_is_clamped() -> None:
    cell = "<w:tc><w:tcPr><w:gridSpan w:val='9999'/></w:tcPr><w:p>" + _run("A") + "</w:p></w:tc>"
    row2 = f"<w:tr>{cell}</w:tr>"
    texts = _texts(_raw_docx(f"<w:tbl><w:tr>{cell}</w:tr>{row2}</w:tbl>"))
    assert max(len(t) for t in texts) < 64 * 20


def _boxes(depth: int) -> str:
    inner = f"<w:p>{_run('deep')}</w:p>"
    for _ in range(depth):
        inner = f"<w:p><w:r><w:pict><w:txbxContent>{inner}</w:txbxContent></w:pict></w:r></w:p>"
    return inner


def test_deeply_nested_text_boxes_fail_typed_not_recursion_error() -> None:
    with pytest.raises(IngestionError) as error:
        _blocks(_raw_docx(_boxes(3000)))
    assert error.value.reason is FailureReason.CORRUPT
    assert error.value.detail_code == "docx_too_deep"


def test_deeply_nested_text_boxes_in_a_table_cell_fail_typed() -> None:
    cell = f"<w:tbl><w:tr><w:tc>{_boxes(3000)}</w:tc></w:tr></w:tbl><w:p/>"
    with pytest.raises(IngestionError) as error:
        _blocks(_raw_docx(cell))
    assert error.value.detail_code == "docx_too_deep"


def test_shallow_text_boxes_are_still_read() -> None:
    assert "deep" in _texts(_raw_docx(_boxes(5)))


def test_a_tracked_deleted_numbered_paragraph_takes_no_number() -> None:
    mark = '<w:rPr><w:del w:id="9" w:author="x"/></w:rPr>'
    gone = _item(
        "",
        ppr_extra=mark,
        runs=f'<w:del w:id="8" w:author="x">{_run("Second", "w:delText")}</w:del>',
    )
    body = _item("First") + gone + _item("Third")
    assert _texts(_raw_docx(body, _decimal_list())) == ["1 First", "2 Third"]


def test_a_numbered_paragraph_with_all_runs_deleted_but_mark_kept_keeps_its_number() -> None:
    runs = f'<w:del w:id="8" w:author="x">{_run("Second", "w:delText")}</w:del>'
    body = _item("First") + _item("", runs=runs) + _item("Third")
    assert _texts(_raw_docx(body, _decimal_list())) == ["1 First", "3 Third"]


def test_an_empty_numbered_paragraph_counts_but_emits_no_label_only_block() -> None:
    body = _item("First") + _item("", runs="") + _item("Third")
    assert _texts(_raw_docx(body, _decimal_list())) == ["1 First", "3 Third"]


def _heading(text: str, level: int) -> str:
    return f'<w:p><w:pPr><w:pStyle w:val="Heading{level}"/></w:pPr>{_run(text)}</w:p>'


def test_a_dotted_clause_that_starts_with_a_unit_like_word_keeps_its_parent() -> None:
    body = _heading("3 Tariffs", 1) + _heading("3.3 A licensee shall pay", 1)
    paths = [b.path for b in _blocks(_raw_docx(body))]
    assert paths == [("3 Tariffs",), ("3 Tariffs", "3.3 A licensee shall pay")]


def test_a_bare_integer_before_a_unit_is_still_not_a_clause() -> None:
    body = _heading("3 Tariffs", 1) + _heading("11 kV supply", 2)
    paths = [b.path for b in _blocks(_raw_docx(body))]
    assert paths == [("3 Tariffs",), ("3 Tariffs", "11 kV supply")]


def test_a_label_is_kept_when_the_text_only_starts_with_the_same_characters() -> None:
    body = _item("10 kV consumers") + _item("Plain") + _item("2 already numbered")
    assert _texts(_raw_docx(body, _decimal_list())) == [
        "1 10 kV consumers",
        "2 Plain",
        "3 2 already numbered",
    ]


def test_a_text_that_already_starts_with_its_label_word_is_not_doubled() -> None:
    assert _texts(_raw_docx(_item("1 Already numbered"), _decimal_list())) == ["1 Already numbered"]


def test_clause_after_a_deeper_clause_pops_back_to_its_level() -> None:
    body = _heading("3 Tariffs", 1) + _heading("3.1.4 Slab", 1) + _heading("3.2 Commercial", 1)
    assert [b.path for b in _blocks(_raw_docx(body))][-1] == ("3 Tariffs", "3.2 Commercial")


def test_a_single_row_table_renders_as_one_joined_row() -> None:
    table = (
        "<w:tbl><w:tr>"
        + "".join(f"<w:tc><w:p>{_run(t)}</w:p></w:tc>" for t in ("Name", "Value"))
        + "</w:tr></w:tbl><w:p/>"
    )
    assert _texts(_raw_docx(table)) == ["Name | Value"]


def _wide_table() -> str:
    header = "".join(f"<w:tc><w:p>{_run('H' * 100)}</w:p></w:tc>" for _ in range(10))
    row = "<w:tr>" + "".join(f"<w:tc><w:p>{_run('v')}</w:p></w:tc>" for _ in range(10)) + "</w:tr>"
    return f"<w:tbl><w:tr>{header}</w:tr>{row * 500}</w:tbl>"


def test_the_output_budget_is_per_document_not_per_table() -> None:
    assert _blocks(_raw_docx(_wide_table() + "<w:p/>"))  # one such table fits ...
    with pytest.raises(IngestionError) as error:  # ... four of them together do not
        _blocks(_raw_docx(_wide_table() * 4 + "<w:p/>"))
    assert error.value.reason is FailureReason.TOO_LARGE


def test_lvl_restart_through_the_reader_restarts_sub_items_after_a_new_parent() -> None:
    body = _item("A", 0) + _item("A one", 1) + _item("A two", 1) + _item("B", 0) + _item("B one", 1)
    assert _texts(_raw_docx(body, _decimal_list())) == [
        "1 A",
        "1.1 A one",
        "1.2 A two",
        "2 B",
        "2.1 B one",
    ]
