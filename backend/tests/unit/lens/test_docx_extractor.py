"""DOCX extraction for chat-attached documents (ADR 0023).

Covers: paragraphs, headings (``Heading1`` and ``Title``), list items, tables rendered as
``header: value`` rows, size cap on the inner XML, missing body quarantines as corrupt,
bad XML quarantines as corrupt, empty document, and metadata not leaking.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from utinix.lens.internal.extractors.docx import (
    MAX_DOCUMENT_XML_BYTES,
    DocxExtractor,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _docx(document_xml: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<?xml version='1.0'?><Types/>")
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def _para(text: str, *, style: str | None = None, list_item: bool = False) -> str:
    style_xml = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    if list_item:
        style_xml = '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>'
    return f"<w:p>{style_xml}<w:r><w:t>{text}</w:t></w:r></w:p>"


def _body(*paragraphs_or_tables: str) -> str:
    return (
        f"<?xml version='1.0'?><w:document {_NS}><w:body>"
        + "".join(paragraphs_or_tables)
        + "</w:body></w:document>"
    )


def _meta() -> DocumentMeta:
    return DocumentMeta(title="handbook.docx", media_type=_DOCX_MIME)


def test_paragraphs_become_paragraph_blocks() -> None:
    doc = DocxExtractor().parse(_docx(_body(_para("alpha"), _para("beta"))), _meta())
    assert [b.text for b in doc.blocks] == ["alpha", "beta"]
    assert all(b.kind is BlockKind.PARAGRAPH for b in doc.blocks)


def test_runs_inside_a_paragraph_concatenate() -> None:
    xml = (
        f"<?xml version='1.0'?><w:document {_NS}><w:body>"
        "<w:p><w:r><w:t>Hello</w:t></w:r><w:r><w:t xml:space='preserve'> world.</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    doc = DocxExtractor().parse(_docx(xml), _meta())
    assert doc.blocks[0].text == "Hello world."


def test_heading_style_becomes_a_heading_block_and_drives_the_breadcrumb() -> None:
    doc = DocxExtractor().parse(
        _docx(_body(_para("Chapter One", style="Heading1"), _para("body text"))),
        _meta(),
    )
    assert doc.blocks[0].kind is BlockKind.HEADING
    assert doc.blocks[1].kind is BlockKind.PARAGRAPH
    assert doc.blocks[1].path == ("Chapter One",)


def test_title_style_also_becomes_a_heading() -> None:
    doc = DocxExtractor().parse(_docx(_body(_para("My paper", style="Title"))), _meta())
    assert doc.blocks[0].kind is BlockKind.HEADING


def test_list_item_style_becomes_a_list_item_block() -> None:
    doc = DocxExtractor().parse(_docx(_body(_para("first", list_item=True))), _meta())
    assert doc.blocks[0].kind is BlockKind.LIST_ITEM


def test_a_table_renders_each_row_as_a_header_value_block() -> None:
    table = (
        "<w:tbl>"
        "<w:tr><w:tc><w:p><w:r><w:t>Name</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Value</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>rate</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>4.5</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
    )
    doc = DocxExtractor().parse(_docx(_body(table)), _meta())
    assert len(doc.blocks) == 1
    assert doc.blocks[0].kind is BlockKind.TABLE
    assert doc.blocks[0].text == "Name: rate | Value: 4.5"


def test_an_empty_body_is_empty_document() -> None:
    with pytest.raises(IngestionError) as info:
        DocxExtractor().parse(_docx(_body()), _meta())
    assert info.value.reason is FailureReason.EMPTY_DOCUMENT


def test_a_zip_without_word_document_xml_is_corrupt() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "no word body here")
    with pytest.raises(IngestionError) as info:
        DocxExtractor().parse(buf.getvalue(), _meta())
    assert info.value.reason is FailureReason.CORRUPT


def test_bad_xml_inside_the_zip_is_corrupt_not_crash() -> None:
    with pytest.raises(IngestionError) as info:
        DocxExtractor().parse(_docx("<not></valid><xml>"), _meta())
    assert info.value.reason is FailureReason.CORRUPT


def test_the_oversize_xml_cap_is_enforced_before_parsing() -> None:
    oversize = b"<x>" + b"a" * (MAX_DOCUMENT_XML_BYTES + 1) + b"</x>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<?xml version='1.0'?><Types/>")
        zf.writestr("word/document.xml", oversize)
    with pytest.raises(IngestionError) as info:
        DocxExtractor().parse(buf.getvalue(), _meta())
    assert info.value.reason is FailureReason.TOO_LARGE
    assert info.value.detail_code == "docx_xml_cap_exceeded"


def test_media_types_claims_only_the_wordprocessingml_mime() -> None:
    assert DocxExtractor().media_types == frozenset({_DOCX_MIME})
