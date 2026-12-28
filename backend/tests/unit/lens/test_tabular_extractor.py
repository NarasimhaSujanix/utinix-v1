"""CSV and TSV: rows as structure, not prose, and bounded so one sheet cannot eat the worker."""

from __future__ import annotations

import pytest

from utinix.lens.internal.extractors.tabular import (
    DEFAULT_MAX_BYTES,
    TabularExtractor,
    sniff_delimiter,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import BlockKind, DocumentMeta


def _meta(media_type: str = "text/csv") -> DocumentMeta:
    return DocumentMeta(title="t", media_type=media_type)


def test_each_row_becomes_a_self_describing_table_block() -> None:
    doc = TabularExtractor().parse(b"slab,rate\n0-100,4.5\n", _meta())
    assert doc.blocks[0].kind is BlockKind.TABLE
    assert doc.blocks[0].text == "slab: 0-100 | rate: 4.5"


def test_a_header_only_sheet_is_an_empty_document() -> None:
    assert TabularExtractor().parse(b"slab,rate\n", _meta()).is_empty()


def test_an_entirely_empty_payload_is_an_empty_document() -> None:
    assert TabularExtractor().parse(b"", _meta()).is_empty()


def test_tabs_are_detected_for_tsv() -> None:
    doc = TabularExtractor().parse(b"a\tb\n1\t2\n", _meta("text/tab-separated-values"))
    assert doc.blocks[0].text == "a: 1 | b: 2"


def test_row_count_beyond_the_cap_is_a_typed_failure() -> None:
    payload = b"a\n" + b"1\n" * 11
    with pytest.raises(IngestionError) as caught:
        TabularExtractor(max_rows=10).parse(payload, _meta())
    assert caught.value.reason is FailureReason.TOO_LARGE


def test_a_payload_beyond_the_byte_cap_raises_before_it_is_decoded() -> None:
    """The guard must run before `decode`, which would otherwise materialise the whole file.

    The payload's body is undecodable, so a UNDECODABLE failure here would prove decoding
    happened first and the memory bound did nothing.
    """
    payload = b"a,b\n" + b"\x81" * 64
    with pytest.raises(IngestionError) as caught:
        TabularExtractor(max_bytes=16).parse(payload, _meta())
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "byte_cap_exceeded"


def test_a_payload_within_the_byte_cap_still_parses() -> None:
    doc = TabularExtractor(max_bytes=64).parse(b"a,b\n1,2\n", _meta())
    assert doc.blocks[0].text == "a: 1 | b: 2"


def test_the_default_byte_cap_is_bounded_well_below_the_worker_budget() -> None:
    assert DEFAULT_MAX_BYTES == 64 * 1024 * 1024


def test_a_ragged_short_row_keeps_only_its_known_columns() -> None:
    doc = TabularExtractor().parse(b"a,b\n1\n", _meta())
    assert doc.blocks[0].text == "a: 1"


def test_a_ragged_long_row_keeps_its_extra_cells() -> None:
    doc = TabularExtractor().parse(b"a\n1,2\n", _meta())
    assert doc.blocks[0].text == "a: 1 | column_2: 2"


def test_blank_cells_are_omitted_rather_than_indexed_as_empty() -> None:
    doc = TabularExtractor().parse(b"a,b,c\n1,,3\n", _meta())
    assert doc.blocks[0].text == "a: 1 | c: 3"


def test_a_fully_blank_row_produces_no_block() -> None:
    doc = TabularExtractor().parse(b"a,b\n,\n1,2\n", _meta())
    assert len(doc.blocks) == 1


def test_a_newline_inside_a_quoted_cell_is_preserved_not_deleted() -> None:
    """A quoted newline is part of the value; deleting it glues two words together."""
    doc = TabularExtractor().parse(b'slab,note\n0-100,"line one\nline two"\n', _meta())
    assert len(doc.blocks) == 1
    assert doc.blocks[0].text == "slab: 0-100 | note: line one\nline two"


def test_a_vertical_tab_is_not_a_record_separator() -> None:
    """`str.splitlines` breaks on \x0b; csv and Excel do not, so neither may we."""
    doc = TabularExtractor().parse(b"slab,note\n0-100,a\x0bb\n", _meta())
    assert len(doc.blocks) == 1
    assert doc.blocks[0].text == "slab: 0-100 | note: a\x0bb"


def test_a_form_feed_is_not_a_record_separator() -> None:
    doc = TabularExtractor().parse(b"slab,note\n0-100,a\x0cb\n", _meta())
    assert len(doc.blocks) == 1
    assert doc.blocks[0].text == "slab: 0-100 | note: a\x0cb"


def test_a_unicode_line_separator_is_not_a_record_separator() -> None:
    payload = "slab,note\n0-100,a\u2028b\n".encode()
    doc = TabularExtractor().parse(payload, _meta())
    assert len(doc.blocks) == 1
    assert doc.blocks[0].text == "slab: 0-100 | note: a\u2028b"


def test_each_row_carries_the_breadcrumb_of_the_document_title() -> None:
    doc = TabularExtractor().parse(b"a\n1\n", DocumentMeta(title="Tariff", media_type="text/csv"))
    assert doc.blocks[0].path == ("Tariff",)


def test_the_extractor_claims_both_tabular_types() -> None:
    assert TabularExtractor().media_types == frozenset({"text/csv", "text/tab-separated-values"})


def test_csv_bom_semicolon_quoted_newline() -> None:
    data = '\ufeffName;Note;Place\r\n"Ravi";"line one\nline two";Hyderabad\r\n'
    doc = TabularExtractor().parse(data.encode(), _meta())
    assert [b.text for b in doc.blocks] == [
        "Name: Ravi | Note: line one\nline two | Place: Hyderabad"
    ]
    assert "\ufeff" not in doc.blocks[0].text


def test_csv_sniffs_delimiters() -> None:
    assert sniff_delimiter("a;b;c\n1;2;3\n") == ";"
    assert sniff_delimiter('a,b\n"x;y",2\n') == ","
    assert sniff_delimiter("a|b|c\n1|2|3") == "|"
    assert sniff_delimiter("") == ","


def test_a_sep_line_names_the_delimiter_and_is_not_a_row() -> None:
    doc = TabularExtractor().parse(b"sep=;\na;b\n1;2\n", _meta())
    assert [b.text for b in doc.blocks] == ["a: 1 | b: 2"]


def test_csv_oversized_field() -> None:
    payload = b'a,b\n"' + b"x" * 200_000 + b'",1\n'
    with pytest.raises(IngestionError) as caught:
        TabularExtractor().parse(payload, _meta())
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "csv_field_too_large"


def test_tsv() -> None:
    doc = TabularExtractor().parse(
        b"Zone\tLoad\nNorth\t42 MW\n", _meta("text/tab-separated-values")
    )
    assert [b.text for b in doc.blocks] == ["Zone: North | Load: 42 MW"]


def test_a_tsv_is_never_sniffed_to_another_delimiter() -> None:
    doc = TabularExtractor().parse(b"a;b\tc\n1;2\t3\n", _meta("text/tab-separated-values"))
    assert doc.blocks[0].text == "a;b: 1;2 | c: 3"


def test_csv_rendered_output_is_capped_relative_to_the_input() -> None:
    header = ",".join(f"{'Column heading ' * 20}{i}" for i in range(60))
    body = "\n".join(",".join("1" for _ in range(60)) for _ in range(800))
    with pytest.raises(IngestionError) as caught:
        TabularExtractor().parse(f"{header}\n{body}".encode(), _meta())
    assert caught.value.reason is FailureReason.TOO_LARGE
    assert caught.value.detail_code == "table_output_too_large"


def test_a_label_column_with_no_header_row_renders_label_value() -> None:
    data = b"Consumer No:,12345678\nName,Ramesh\nBill Date,01-04-2024\n"
    doc = TabularExtractor().parse(data, _meta())
    assert [b.text for b in doc.blocks] == [
        "Consumer No: 12345678",
        "Name: Ramesh",
        "Bill Date: 01-04-2024",
    ]
    assert all(b.kind is BlockKind.TABLE for b in doc.blocks)


def test_an_ordinary_header_sheet_is_not_mistaken_for_key_value() -> None:
    doc = TabularExtractor().parse(b"Category,Rate\nLT-1,4.50\nLT-2,6.00\n", _meta())
    assert [b.text for b in doc.blocks] == [
        "Category: LT-1 | Rate: 4.50",
        "Category: LT-2 | Rate: 6.00",
    ]


def test_repeated_headers_are_disambiguated() -> None:
    doc = TabularExtractor().parse(b"Rate,Rate\n1,2\n", _meta())
    assert doc.blocks[0].text == "Rate: 1 | Rate (2): 2"


@pytest.mark.parametrize("first_line", [b'sep="\n', b"sep=\r\n"])
def test_a_sep_line_naming_an_unusable_delimiter_is_a_typed_corrupt_failure(
    first_line: bytes,
) -> None:
    with pytest.raises(IngestionError) as caught:
        TabularExtractor().parse(first_line + b"a,b\n1,2\n", _meta())
    assert caught.value.reason is FailureReason.CORRUPT
    assert caught.value.detail_code == "csv_invalid"
