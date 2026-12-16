"""CSV and TSV: rows as structure, not prose, and bounded so one sheet cannot eat the worker."""

from __future__ import annotations

import pytest

from utinix.lens.internal.extractors.tabular import DEFAULT_MAX_BYTES, TabularExtractor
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
