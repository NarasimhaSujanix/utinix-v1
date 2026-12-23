"""Text, Markdown, HTML and XML, including bytes that do not decode cleanly."""

from __future__ import annotations

import pytest

from utinix.lens.internal.extractors.tabular import TabularExtractor
from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta


def _meta(media_type: str) -> DocumentMeta:
    return DocumentMeta(title="t", media_type=media_type)


def test_plain_text_becomes_paragraph_blocks() -> None:
    doc = TextExtractor().parse(b"alpha\n\nbeta", _meta("text/plain"))
    assert [block.text for block in doc.blocks] == ["alpha", "beta"]


def test_markdown_headings_become_heading_blocks_with_a_breadcrumb() -> None:
    doc = TextExtractor().parse(b"# Tariff\n\nbody text", _meta("text/markdown"))
    assert doc.blocks[0].kind is BlockKind.HEADING
    assert doc.blocks[1].path == ("Tariff",)


def test_markdown_nests_breadcrumbs_by_heading_depth() -> None:
    source = b"# Order\n\n## Section 3\n\nthe clause body"
    doc = TextExtractor().parse(source, _meta("text/markdown"))
    assert doc.blocks[-1].path == ("Order", "Section 3")


def test_a_deeper_heading_replaces_a_sibling_not_its_parent() -> None:
    source = b"# Order\n\n## Three\n\nbody three\n\n## Four\n\nbody four"
    doc = TextExtractor().parse(source, _meta("text/markdown"))
    assert doc.blocks[-1].path == ("Order", "Four")


def test_html_tags_are_stripped() -> None:
    doc = TextExtractor().parse(b"<p>hello <b>world</b></p>", _meta("text/html"))
    assert doc.text() == "hello world"


def test_html_script_and_style_contents_are_dropped() -> None:
    source = b"<style>p{color:red}</style><p>real text</p><script>alert(1)</script>"
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert doc.text() == "real text"


def test_text_either_side_of_a_dropped_tag_is_not_spliced_together() -> None:
    source = b"<p>Hello<script>junk</script>World</p>"
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert [block.text for block in doc.blocks] == ["Hello", "World"]


def test_html_headings_become_heading_blocks() -> None:
    doc = TextExtractor().parse(b"<h1>Tariff</h1><p>body</p>", _meta("text/html"))
    assert doc.blocks[0].kind is BlockKind.HEADING
    assert doc.blocks[1].path == ("Tariff",)


def test_an_html_table_row_becomes_one_table_block_not_a_block_per_cell() -> None:
    """Only TABLE blocks are protected from being split and packed by the chunker, so a row
    emitted as loose paragraphs gets scattered into the surrounding prose."""
    source = (
        b"<h2>Tariff</h2><table>"
        b"<tr><th>slab</th><th>rate</th></tr>"
        b"<tr><td>0-100</td><td>4.50</td></tr>"
        b"</table>"
    )
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert [(block.kind, block.text) for block in doc.blocks] == [
        (BlockKind.HEADING, "Tariff"),
        (BlockKind.TABLE, "slab: 0-100 | rate: 4.50"),
    ]
    assert doc.blocks[1].path == ("Tariff",)


def test_an_html_table_and_the_same_data_as_csv_produce_the_same_chunk_text() -> None:
    html = TextExtractor().parse(
        b"<table><tr><th>slab</th><th>rate</th></tr><tr><td>0-100</td><td>4.5</td></tr></table>",
        _meta("text/html"),
    )
    sheet = TabularExtractor().parse(b"slab,rate\n0-100,4.5\n", _meta("text/csv"))
    assert html.blocks[0].text == sheet.blocks[0].text


def test_an_html_table_without_a_header_row_falls_back_to_column_numbers() -> None:
    source = b"<table><tr><td>0-100</td><td>4.5</td></tr></table>"
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert doc.blocks[0].kind is BlockKind.TABLE
    assert doc.blocks[0].text == "column_1: 0-100 | column_2: 4.5"


@pytest.mark.parametrize(
    "row",
    [
        '<th scope="row">0-100</th><td>4.5</td>',
        '<td>0-100</td><th scope="row">4.5</th>',
    ],
)
def test_a_mixed_header_and_data_row_is_not_discarded_as_column_headers(row: str) -> None:
    source = f"<table><tr>{row}</tr></table>".encode()
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert [(block.kind, block.text) for block in doc.blocks] == [
        (BlockKind.TABLE, "column_1: 0-100 | column_2: 4.5"),
    ]


def test_an_html_table_does_not_scatter_cells_into_the_surrounding_prose() -> None:
    source = b"<p>before</p><table><tr><td>a</td><td>b</td></tr></table><p>after</p>"
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert [block.kind for block in doc.blocks] == [
        BlockKind.PARAGRAPH,
        BlockKind.TABLE,
        BlockKind.PARAGRAPH,
    ]


def test_whitespace_between_html_cells_does_not_shift_the_columns() -> None:
    source = (
        b"<table>\n  <tr>\n    <th>slab</th>\n    <th>rate</th>\n  </tr>\n"
        b"  <tr>\n    <td>0-100</td>\n    <td>4.5</td>\n  </tr>\n</table>"
    )
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert doc.blocks[0].text == "slab: 0-100 | rate: 4.5"


@pytest.mark.parametrize("tag", ["script", "style"])
def test_dropped_tags_inside_a_cell_preserve_one_table_row(tag: str) -> None:
    source = (
        "<table><tr><th>slab</th><th>note</th></tr>"
        f"<tr><td>0-100</td><td>Hello<{tag}>junk</{tag}>World</td></tr></table>"
    ).encode()
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert [(block.kind, block.text) for block in doc.blocks] == [
        (BlockKind.TABLE, "slab: 0-100 | note: Hello World"),
    ]


@pytest.mark.parametrize(
    ("cell", "value"),
    [
        ("4.<b>50</b>", "4.50"),
        ("line one<br>line two", "line one line two"),
        ("<p>line one</p><p>line two</p>", "line one line two"),
    ],
)
def test_cell_markup_preserves_values_and_block_boundaries(cell: str, value: str) -> None:
    source = f"<table><tr><th>rate</th></tr><tr><td>{cell}</td></tr></table>".encode()
    doc = TextExtractor().parse(source, _meta("text/html"))
    assert [(block.kind, block.text) for block in doc.blocks] == [
        (BlockKind.TABLE, f"rate: {value}"),
    ]


def test_a_utf8_bom_is_not_part_of_the_text() -> None:
    assert TextExtractor().parse(b"\xef\xbb\xbfalpha", _meta("text/plain")).text() == "alpha"


def test_a_utf8_bom_over_cp1252_bytes_falls_through_instead_of_escaping() -> None:
    """A Windows editor writes the BOM, then a cp1252 body. That must not escape as a raw
    UnicodeDecodeError: the orchestrator catches only IngestionError, so the job would never
    be persisted and never audited."""
    payload = b"\xef\xbb\xbfTariff for caf\xe9 consumers is 4.5 per unit.\n"
    doc = TextExtractor().parse(payload, _meta("text/plain"))
    assert doc.text() == "Tariff for café consumers is 4.5 per unit."


def test_a_utf8_bom_over_bytes_nothing_decodes_is_a_typed_failure() -> None:
    with pytest.raises(IngestionError) as caught:
        TextExtractor().parse(b"\xef\xbb\xbf\x81\x8d\x8f\x90\x9d", _meta("text/plain"))
    assert caught.value.reason is FailureReason.UNDECODABLE


def test_utf16_is_decoded_by_its_bom() -> None:
    assert TextExtractor().parse("alpha".encode("utf-16"), _meta("text/plain")).text() == "alpha"


def test_a_utf32le_bom_is_not_misread_as_utf16() -> None:
    """b"\xff\xfe\x00\x00" is the UTF-32LE BOM and also prefixes the UTF-16LE one."""
    doc = TextExtractor().parse(b"\xff\xfe\x00\x00h\x00\x00\x00", _meta("text/plain"))
    assert doc.text() == "h"


def test_a_utf32be_bom_is_decoded_as_utf32() -> None:
    doc = TextExtractor().parse(b"\x00\x00\xfe\xff\x00\x00\x00h", _meta("text/plain"))
    assert doc.text() == "h"


def test_a_truncated_utf32_payload_is_a_typed_failure() -> None:
    with pytest.raises(IngestionError) as caught:
        TextExtractor().parse(b"\xff\xfe\x00\x00h\x00", _meta("text/plain"))
    assert caught.value.reason is FailureReason.UNDECODABLE


def test_cp1252_bytes_are_recovered_rather_than_mojibaked() -> None:
    doc = TextExtractor().parse(b"caf\xe9 tariff", _meta("text/plain"))
    assert doc.text() == "café tariff"


def test_undecodable_bytes_raise_a_typed_failure_not_unicodedecodeerror() -> None:
    with pytest.raises(IngestionError) as caught:
        TextExtractor().parse(b"\x81\x8d\x8f\x90\x9d", _meta("text/plain"))
    assert caught.value.reason is FailureReason.UNDECODABLE


def test_an_empty_payload_parses_to_an_empty_document() -> None:
    assert TextExtractor().parse(b"", _meta("text/plain")).is_empty()


def test_the_extractor_claims_the_three_text_types() -> None:
    # application/xml belongs to the XML extractor, which delegates malformed XML back here.
    assert TextExtractor().media_types == frozenset({"text/plain", "text/markdown", "text/html"})


def test_text_extractor_refuses_over_byte_cap() -> None:
    with pytest.raises(IngestionError) as caught:
        TextExtractor(max_bytes=10).parse(b"x" * 11, _meta("text/plain"))
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "byte_cap_exceeded"


def test_text_extractor_accepts_exactly_the_byte_cap() -> None:
    assert not TextExtractor(max_bytes=10).parse(b"x" * 10, _meta("text/plain")).is_empty()
