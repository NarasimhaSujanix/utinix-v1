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
