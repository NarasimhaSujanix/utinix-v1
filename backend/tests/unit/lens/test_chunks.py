"""Chunking a masked document into citable units with exact spans."""

from __future__ import annotations

from utinix.lens.internal.chunks import (
    DEFAULT_OVERLAP_CHARS,
    DEFAULT_TARGET_CHARS,
    chunk_document,
)
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, MaskedDocument, as_masked


def _para(text: str, path: tuple[str, ...] = ()) -> Block:
    return Block(kind=BlockKind.PARAGRAPH, text=text, path=path)


def _table(text: str) -> Block:
    return Block(kind=BlockKind.TABLE, text=text)


def _masked(*blocks: Block) -> MaskedDocument:
    return as_masked(
        meta=DocumentMeta(title="t", media_type="text/plain"), blocks=blocks, redaction_count=0
    )


def test_short_blocks_pack_into_one_chunk() -> None:
    assert len(chunk_document(_masked(_para("alpha"), _para("beta")), target_chars=100)) == 1


def test_a_short_table_row_is_never_split() -> None:
    chunks = chunk_document(_masked(_table("a: " + "x" * 90)), target_chars=100)
    assert len(chunks) == 1


def test_a_table_block_is_not_packed_with_prose() -> None:
    chunks = chunk_document(_masked(_para("intro"), _table("a: 1")), target_chars=1000)
    assert [chunk.text for chunk in chunks] == ["intro", "a: 1"]


def test_a_long_prose_block_splits_with_overlap() -> None:
    body = ". ".join(f"sentence {index}" for index in range(200))
    chunks = chunk_document(_masked(_para(body)), target_chars=400, overlap_chars=80)
    assert len(chunks) > 1
    assert all(len(chunk.text) <= 400 + 80 for chunk in chunks)


def test_prose_with_no_sentence_boundary_hard_cuts_at_the_target() -> None:
    """A run of text with nowhere to break must not degenerate into tiny chunks."""
    chunks = chunk_document(_masked(_para("x" * 1000)), target_chars=300, overlap_chars=0)
    assert [len(chunk.text) for chunk in chunks] == [300, 300, 300, 100]


def test_every_chunk_carries_the_breadcrumb_of_its_block() -> None:
    doc = _masked(_para("body", path=("Tariff", "3", "3.2")))
    assert chunk_document(doc)[0].breadcrumb == ("Tariff", "3", "3.2")


def test_blocks_with_different_breadcrumbs_do_not_share_a_chunk() -> None:
    doc = _masked(_para("a", path=("One",)), _para("b", path=("Two",)))
    chunks = chunk_document(doc, target_chars=1000)
    assert [chunk.breadcrumb for chunk in chunks] == [("One",), ("Two",)]


def test_spans_index_into_the_document_text() -> None:
    doc = _masked(_para("alpha"), _table("beta"))
    text = doc.text()
    for chunk in chunk_document(doc, target_chars=5):
        assert text[chunk.span.start : chunk.span.end] == chunk.text


def test_spans_of_a_split_block_also_index_into_the_document_text() -> None:
    body = ". ".join(f"sentence {index}" for index in range(60))
    doc = _masked(_para(body))
    text = doc.text()
    for chunk in chunk_document(doc, target_chars=200, overlap_chars=0):
        assert text[chunk.span.start : chunk.span.end] == chunk.text


def test_spans_match_the_chunk_text_even_with_overlap() -> None:
    """The quote a citation shows must be recoverable from the stored span, always."""
    body = ". ".join(f"sentence {index}" for index in range(60))
    doc = _masked(_para(body))
    text = doc.text()
    chunks = chunk_document(doc, target_chars=200, overlap_chars=60)
    assert len(chunks) > 1
    for chunk in chunks:
        assert text[chunk.span.start : chunk.span.end] == chunk.text


def test_overlap_makes_consecutive_chunks_share_text() -> None:
    body = ". ".join(f"sentence {index}" for index in range(60))
    chunks = chunk_document(_masked(_para(body)), target_chars=200, overlap_chars=60)
    assert chunks[1].span.start < chunks[0].span.end


def test_ordinals_are_dense_and_zero_based() -> None:
    doc = _masked(*[_para(f"p{index}" * 400) for index in range(5)])
    chunks = chunk_document(doc, target_chars=300)
    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))


def test_an_empty_document_yields_no_chunks() -> None:
    assert chunk_document(_masked()) == ()


def test_a_whitespace_only_block_yields_no_chunk() -> None:
    assert chunk_document(_masked(_para("   \n\t"))) == ()


def test_the_page_of_a_block_reaches_its_chunk() -> None:
    doc = as_masked(
        meta=DocumentMeta(title="t", media_type="application/pdf"),
        blocks=(Block(kind=BlockKind.PARAGRAPH, text="body", page=7),),
        redaction_count=0,
    )
    assert chunk_document(doc)[0].page == 7


def _row(index: int) -> Block:
    return _table(f"code: {index}; fee: {index * 10} rupees for the service")


def test_table_with_2000_rows_never_split_or_overlapped() -> None:
    doc = _masked(*[_table(f"id: {i}; zone: zone {i % 9}; load: {i * 7} kW") for i in range(2000)])
    chunks = chunk_document(doc, target_chars=1800, overlap_chars=200)
    lines = [line for chunk in chunks for line in chunk.text.split("\n") if line]
    assert len(chunks) < 2000
    assert len(lines) == 2000
    assert all(line.startswith("id: ") for line in lines)
    assert len(set(lines)) == 2000


def test_no_overlap_after_table_rows() -> None:
    prose = _para(". ".join(f"sentence {index} about tariffs" for index in range(30)))
    doc = _masked(prose, *[_row(i) for i in range(20)], prose)
    chunks = chunk_document(doc, target_chars=300, overlap_chars=100)
    row_lines = [
        line for chunk in chunks for line in chunk.text.split("\n") if line.startswith("code:")
    ]
    assert len(row_lines) == 20
    for chunk in chunks:
        first = chunk.text.split("\n")[0]
        assert not (first and not first.startswith("code:") and "rupees" in first)
    text = doc.text()
    assert all(text[chunk.span.start : chunk.span.end] == chunk.text for chunk in chunks)


def test_long_table_row_split_between_pairs() -> None:
    row = "; ".join(f"column{i}: value {i}" for i in range(400))
    doc = _masked(_table(row))
    chunks = chunk_document(doc, target_chars=500, overlap_chars=100)
    assert len(chunks) > 1
    assert all(len(chunk.text) <= 500 for chunk in chunks)
    assert all(part.startswith("column") for chunk in chunks for part in chunk.text.split("; "))
    text = doc.text()
    assert all(text[chunk.span.start : chunk.span.end] == chunk.text for chunk in chunks)


def test_50kb_paragraph_without_sentence_ends() -> None:
    words = " ".join(f"word{i}" for i in range(7000))
    assert len(words) > 50_000
    assert "." not in words
    doc = _masked(_para(words))
    chunks = chunk_document(doc)
    assert all(len(chunk.text) <= DEFAULT_TARGET_CHARS + DEFAULT_OVERLAP_CHARS for chunk in chunks)
    text = doc.text()
    assert all(text[chunk.span.start : chunk.span.end] == chunk.text for chunk in chunks)
    # Cuts fall after a space, so no word is cut in two at a chunk's end.
    assert all(chunk.text.endswith(" ") for chunk in chunks[:-1])
    solid = chunk_document(_masked(_para("x" * 50_000)), overlap_chars=0)
    assert "".join(chunk.text for chunk in solid) == "x" * 50_000


def test_every_chunk_of_an_oversized_cell_fits_the_target() -> None:
    for cell in ("y" * 1200, "word " * 300):
        doc = _masked(_table(f"note: {cell}"))
        chunks = chunk_document(doc, target_chars=500, overlap_chars=100)
        assert len(chunks) > 1
        assert all(len(chunk.text) <= 500 for chunk in chunks)
        text = doc.text()
        assert all(text[chunk.span.start : chunk.span.end] == chunk.text for chunk in chunks)
