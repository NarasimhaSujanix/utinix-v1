"""Heading-only sections and mask-safe overlap in the chunker."""

from __future__ import annotations

import re

import pytest

from utinix.lens.internal.chunks import chunk_document
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, MaskedDocument, as_masked


def _heading(text: str, path: tuple[str, ...]) -> Block:
    return Block(kind=BlockKind.HEADING, text=text, path=path)


def _para(text: str, path: tuple[str, ...] = ()) -> Block:
    return Block(kind=BlockKind.PARAGRAPH, text=text, path=path)


def _masked(*blocks: Block) -> MaskedDocument:
    return as_masked(
        meta=DocumentMeta(title="t", media_type="text/plain"), blocks=blocks, redaction_count=0
    )


def test_heading_only_sections_merge_forward() -> None:
    doc = _masked(
        _heading("3 Tariffs", ("3 Tariffs",)),
        _heading("3.1 Domestic", ("3 Tariffs", "3.1 Domestic")),
        _para("Slab rates apply.", ("3 Tariffs", "3.1 Domestic")),
        _heading("Annexure B", ("Annexure B",)),
    )
    chunks = chunk_document(doc)
    assert len(chunks) == 1
    assert chunks[0].text == "3 Tariffs\n\n3.1 Domestic\n\nSlab rates apply.\n\nAnnexure B"
    assert chunks[0].breadcrumb == ("3 Tariffs", "3.1 Domestic")


def test_heading_only_sibling_section_is_its_own_chunk() -> None:
    order = ("Tariff Order",)
    late = (*order, "4. Late payment surcharge at 1.25 percent per month applies")
    deposit = (*order, "5. Security deposit")
    doc = _masked(
        _heading(order[0], order),
        _heading(late[-1], late),
        _heading(deposit[-1], deposit),
        _para("Two months of average billing.", deposit),
    )
    chunks = chunk_document(doc)
    holding = [chunk for chunk in chunks if "1.25 percent" in chunk.text]
    assert len(holding) == 1
    assert holding[0].breadcrumb == late
    assert "Two months" not in holding[0].text
    body = next(chunk for chunk in chunks if "Two months" in chunk.text)
    assert body.breadcrumb == deposit
    # A chunk's text is a contiguous slice of the document, so a parent separated from the child
    # by a sibling cannot be carried in; it stays its own chunk and the breadcrumb still names it.
    assert body.breadcrumb[0] == "Tariff Order"
    assert any(chunk.text == "Tariff Order" for chunk in chunks)


def test_empty_sibling_heading_is_not_merged_into_the_next_section() -> None:
    doc = _masked(
        _heading("4 Billing", ("4 Billing",)),
        _heading("5 Metering", ("5 Metering",)),
        _para("Meters are read monthly.", ("5 Metering",)),
        _heading("6 Supply", ("6 Supply",)),
        _heading("6.1 Hours", ("6 Supply", "6.1 Hours")),
        _para("Supply is 24 hours.", ("6 Supply", "6.1 Hours")),
    )
    chunks = chunk_document(doc)
    assert chunks[0].text == "4 Billing"
    assert "4 Billing" not in chunks[1].text
    assert "6 Supply" in chunks[2].text


def test_spans_stay_exact_when_headings_merge() -> None:
    doc = _masked(_heading("A", ("A",)), _heading("A.1", ("A", "A.1")), _para("body", ("A", "A.1")))
    text = doc.text()
    for chunk in chunk_document(doc):
        assert text[chunk.span.start : chunk.span.end] == chunk.text
    assert [chunk.ordinal for chunk in chunk_document(doc)] == [0]


def test_a_trailing_heading_after_a_table_stands_alone() -> None:
    doc = _masked(
        Block(kind=BlockKind.TABLE, text="a: 1"),
        _heading("Annexure", ("Annexure",)),
    )
    assert [chunk.text for chunk in chunk_document(doc)] == ["a: 1", "Annexure"]


_MASKS = ("XXXX XXXX 0124", "XXXXXX3210", "XXXXX1234X", "SBIN0XXXXXX", "[NAME]", "[EMAIL]")


def _whole_masks_only(chunks_text: list[str], mask: str) -> None:
    """Every chunk holds the mask whole or not at all: stripping whole masks leaves no residue."""
    assert any(mask in text for text in chunks_text)
    for text in chunks_text:
        residue = text.replace(mask, "")
        assert not re.search(r"X|[\[\]]|\d", residue), residue[-20:]


@pytest.mark.parametrize("mask", _MASKS)
@pytest.mark.parametrize("offset", range(-3, 4))
def test_split_long_never_cuts_a_marker(mask: str, offset: int) -> None:
    """Whatever the cut or overlap edge would have hit, no chunk holds half a mask."""
    target = 100
    text = "a" * (target - len(mask) // 2 + offset) + " " + mask + " " + "b" * 150
    chunks = chunk_document(_masked(_para(text)), target_chars=target, overlap_chars=10)
    _whole_masks_only([chunk.text for chunk in chunks], mask)


@pytest.mark.parametrize("overlap", range(2, 14))
def test_overlap_edge_never_lands_inside_a_mask(overlap: int) -> None:
    mask = "XXXX XXXX 0124"
    text = "word " * 18 + mask + " tail" * 30
    chunks = chunk_document(_masked(_para(text)), target_chars=100, overlap_chars=overlap)
    assert len(chunks) > 1
    _whole_masks_only([chunk.text for chunk in chunks], mask)
    assert all(chunk.span.end - chunk.span.start == len(chunk.text) for chunk in chunks)


@pytest.mark.parametrize(
    ("lead", "mask"),
    [
        ("wwwwww", "XXXX XXXX 0124"),
        ("", "MH-XXXX0124"),
        ("x ", "XXXX XXXX 0124"),
    ],
)
@pytest.mark.parametrize("target", range(30, 61))
def test_masks_glued_to_letters_or_at_the_target_edge_stay_whole(
    lead: str, mask: str, target: int
) -> None:
    text = "a" * (target - len(lead) - 4) + lead + mask + " " + "b" * 90
    for overlap in (0, 7, 15):
        chunks = chunk_document(_masked(_para(text)), target_chars=target, overlap_chars=overlap)
        _whole_masks_only([chunk.text for chunk in chunks], mask)


def test_a_long_run_of_x_is_not_a_mask_and_respects_the_target() -> None:
    chunks = chunk_document(_masked(_para("X" * 5000)), target_chars=100, overlap_chars=0)
    assert all(len(chunk.text) <= 100 for chunk in chunks)
    assert "".join(chunk.text for chunk in chunks) == "X" * 5000


def test_a_heading_stays_with_the_first_numbered_clause_under_it() -> None:
    """The breadcrumbs of "3. Supersession" and "3.1 ..." differ, but a heading alone answers
    nothing and the clause alone does not say what it is about."""
    three = ("3. Supersession",)
    document = _masked(
        Block(BlockKind.HEADING, "3. Supersession", path=three),
        Block(BlockKind.PARAGRAPH, "3.1 The 2019 rules are repealed.", path=(*three, "3.1")),
        Block(BlockKind.PARAGRAPH, "3.2 Leave earned is kept.", path=(*three, "3.2")),
    )
    chunks = chunk_document(document)
    assert [(c.text, c.breadcrumb) for c in chunks] == [
        ("3. Supersession\n\n3.1 The 2019 rules are repealed.", (*three, "3.1")),
        ("3.2 Leave earned is kept.", (*three, "3.2")),
    ]
    assert all(document.text()[c.span.start : c.span.end] == c.text for c in chunks)


def test_a_heading_stays_with_the_table_under_it_but_not_with_an_unrelated_clause() -> None:
    rates = ("8. Rates",)
    table = Block(BlockKind.TABLE, "Slab: 0-50 | Rate: Rs 2.90", path=rates)
    heading = Block(BlockKind.HEADING, "8. Rates", path=rates)
    after = Block(BlockKind.PARAGRAPH, "Rates exclude duty.", path=rates)
    assert [c.text for c in chunk_document(_masked(heading, table, after))] == [
        "8. Rates\n\nSlab: 0-50 | Rate: Rs 2.90",
        "Rates exclude duty.",
    ]
    other = Block(BlockKind.PARAGRAPH, "9.1 Other matter.", path=("9. Other", "9.1"))
    assert [c.text for c in chunk_document(_masked(heading, other))] == [
        "8. Rates",
        "9.1 Other matter.",
    ]
