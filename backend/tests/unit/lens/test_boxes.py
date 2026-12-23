"""Page boxes: the rotation math, clamping, merging, chunk boxes and the wire.

Ported from the hybrid pipeline's `test_pdf_box_rotation_math`, `test_pdf_text_layer_with_boxes`
(the box part), `test_pdf_rotated_page` and `test_pdf_zero_area_mediabox` (the box part).
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from tests.unit.lens.pdf_builder import minimal_pdf
from utinix.lens.internal.boxes import MAX_BOXES_PER_CHUNK, clamp_box, merge_boxes, pdf_box
from utinix.lens.internal.chunks import (
    _place,  # pyright: ignore[reportPrivateUsage] - the span-to-boxes step under test
    _Region,  # pyright: ignore[reportPrivateUsage] - same
    _region_boxes,  # pyright: ignore[reportPrivateUsage] - same
    chunk_document,
)
from utinix.lens.internal.extractors import pdfium_text
from utinix.lens.internal.extractors.pdfium_text import (
    PdfiumTextExtractor,
    group_lines,
    reading_order,
)
from utinix.lens.internal.model import (
    Block,
    BlockKind,
    Box,
    DocumentMeta,
    ParsedDocument,
    as_masked,
)
from utinix.lens.internal.wire import document_from_wire, document_to_wire
from utinix.pulse.metrics import openmetrics_text

_META = DocumentMeta(title="t.pdf", media_type="application/pdf")
_LETTER = (0.0, 0.0, 612.0, 792.0)
_TOP_LEFT = (0.0, 692.0, 100.0, 792.0)  # the 100 x 100 corner at the top left of a letter page
_THREE = "First line here\nSecond line here\nThird line here"


def _parse(payload: bytes) -> ParsedDocument:
    return PdfiumTextExtractor().parse(payload, _META)


# ---------------------------------------------------------------- the math


def test_pdf_box_rotation_math() -> None:
    box = pdf_box(1, _TOP_LEFT, _LETTER, 0)
    assert box is not None
    assert (box.x0, box.y0) == (0, 0)
    turned = pdf_box(1, _TOP_LEFT, _LETTER, 90)
    assert turned is not None
    assert (turned.x1, turned.y0) == (1.0, 0)
    assert pdf_box(1, (0, 0, 1, 1), (0, 0, 0, 0), 0) is None  # degenerate page box


@pytest.mark.parametrize(("rotation", "corner"), [(0, "tl"), (90, "tr"), (180, "br"), (270, "bl")])
def test_the_top_left_corner_moves_with_the_rotation(rotation: int, corner: str) -> None:
    box = pdf_box(1, (0, 700, 61.2, 792), _LETTER, rotation)
    assert box is not None
    assert (box.x0 == 0, box.y0 == 0) == {
        "tl": (True, True),
        "tr": (False, True),
        "br": (False, False),
        "bl": (True, False),
    }[corner]
    far = pdf_box(1, (550.8, 0, 612, 92), _LETTER, rotation)  # the bottom-right corner
    assert far is not None
    assert (far.x0 == 0, far.y0 == 0, far.x1 == 1, far.y1 == 1) == {
        0: (False, False, True, True),
        90: (True, False, False, True),
        180: (True, True, False, False),
        270: (False, True, True, False),
    }[rotation]


def test_the_crop_box_offset_is_removed() -> None:
    box = pdf_box(2, (150, 150, 200, 200), (100, 100, 300, 300), 0)
    assert box == Box(2, 0.25, 0.5, 0.5, 0.75)


@pytest.mark.parametrize("page_box", [(0, 0, 0, 0), (0, 0, 612, 0), (5, 5, 5, 700), (0, 0, -1, -1)])
def test_a_zero_area_page_gives_no_box_and_never_divides_by_zero(
    page_box: tuple[float, float, float, float],
) -> None:
    assert pdf_box(1, (0, 0, 10, 10), page_box, 0) is None
    assert pdf_box(1, (0, 0, 10, 10), page_box, 90) is None


def test_a_non_finite_rect_or_page_gives_no_box() -> None:
    assert pdf_box(1, (0, 0, math.inf, 10), _LETTER, 0) is None
    assert pdf_box(1, (math.nan, 0, 10, 10), _LETTER, 0) is None
    assert pdf_box(1, (0, 0, 10, 10), (0, 0, math.inf, 792), 0) is None


def test_clamp_keeps_boxes_inside_the_page_and_drops_degenerate_ones() -> None:
    assert clamp_box(1, -0.5, -0.5, 1.5, 2.0) == Box(1, 0.0, 0.0, 1.0, 1.0)
    assert clamp_box(1, 0.9, 0.2, 0.1, 0.4) == Box(1, 0.1, 0.2, 0.9, 0.4)  # inverted is mended
    assert clamp_box(1, 0.3, 0.3, 0.3, 0.6) is None  # no width
    assert clamp_box(1, 0.3, 0.6, 0.5, 0.6) is None  # no height
    assert clamp_box(1, 1.2, 0.0, 1.5, 1.0) is None  # outside, clamps to a line
    assert clamp_box(1, math.nan, 0, 1, 1) is None
    assert clamp_box(1, 0, 0, math.inf, 1) is None
    assert clamp_box(1, 0, -math.inf, 1, 1) is None
    assert clamp_box(0, 0, 0, 1, 1) is None  # pages count from 1


def test_merge_keeps_reading_order_and_drops_repeats() -> None:
    a, b = Box(1, 0.1, 0.1, 0.5, 0.2), Box(1, 0.1, 0.3, 0.5, 0.4)
    assert merge_boxes([a, b, a]) == (a, b)


def test_over_the_cap_the_boxes_merge_per_page() -> None:
    many = [Box(1, 0.1, i / 1000, 0.9, i / 1000 + 0.0005) for i in range(300)]
    many.append(Box(2, 0.2, 0.2, 0.3, 0.3))
    merged = merge_boxes(many)
    assert len(merged) == 2
    assert merged[0].page == 1
    assert (merged[0].y0, merged[0].y1) == (0.0, pytest.approx(0.2995))
    assert merged[1] == Box(2, 0.2, 0.2, 0.3, 0.3)


def test_never_more_than_the_cap_even_across_many_pages() -> None:
    many = [Box(page, 0.1, 0.1, 0.2, 0.2) for page in range(1, 400)]
    assert len(merge_boxes(many)) == MAX_BOXES_PER_CHUNK


# ---------------------------------------------------------------- the PDF text extractor


def test_pdf_text_layer_with_boxes() -> None:
    doc = _parse(
        minimal_pdf(["First paragraph on the first page.", "Page two text about meter reading."])
    )
    assert [b.page for b in doc.blocks] == [1, 2]
    for block in doc.blocks:
        assert len(block.boxes) == 1
        (box,) = block.boxes
        assert box.page == block.page
        assert 0 <= box.x0 < box.x1 <= 1
        assert 0 <= box.y0 < box.y1 <= 1


def test_the_box_of_a_paragraph_covers_all_its_lines() -> None:
    one = _parse(minimal_pdf(["First line here"])).blocks[0].boxes[0]
    three = _parse(minimal_pdf([_THREE])).blocks[0].boxes[0]
    assert three.y1 > one.y1  # the paragraph reaches further down the page
    assert three.y0 == pytest.approx(one.y0)


@pytest.mark.parametrize("rotate", [90, 270])
def test_a_turned_page_keeps_its_lines_in_order_and_joined(rotate: int) -> None:
    doc = _parse(minimal_pdf([_THREE], rotate=rotate))
    assert [b.text for b in doc.blocks] == [_THREE]
    (box,) = doc.blocks[0].boxes
    assert 0 <= box.x0 < box.x1 <= 1
    assert 0 <= box.y0 < box.y1 <= 1
    # Lines run along the displayed page: the box is tall, not wide.
    assert box.y1 - box.y0 > box.x1 - box.x0


def test_pdf_rotated_page() -> None:
    doc = _parse(minimal_pdf([_THREE], rotate=90))
    assert "Second line here" in doc.text()
    (box,) = doc.blocks[0].boxes
    assert box.y1 - box.y0 > box.x1 - box.x0


def test_turned_page_lines_are_put_in_page_space_reading_order() -> None:
    low, high = ("low", (0.0, 10.0, 50.0, 20.0)), ("high", (40.0, 50.0, 50.0, 60.0))
    right, left = ("right", (60.0, 50.0, 90.0, 60.0)), ("left", (0.0, 51.0, 30.0, 61.0))
    shuffled = [low, right, high, left]
    assert [t for t, _ in reading_order(shuffled, 90)] == ["left", "high", "right", "low"]
    assert reading_order(shuffled, 0) == shuffled  # an upright page is left alone
    tall = [("a", (0.0, 0.0, 10.0, 90.0)), ("b", (20.0, 0.0, 30.0, 90.0))]
    assert reading_order(tall, 90) == tall  # text turned in the stream already reads in order


def test_pdf_zero_area_mediabox() -> None:
    doc = _parse(minimal_pdf(["The distribution company bills."], mediabox=(0, 0, 0, 0)))
    assert "distribution company" in doc.text()
    assert all(not block.boxes for block in doc.blocks)  # no box, and no crash


def test_the_crop_box_decides_where_a_box_sits() -> None:
    plain = _parse(minimal_pdf(["First line here"])).blocks[0].boxes[0]
    cropped = _parse(minimal_pdf(["First line here"], cropbox=(0, 0, 100, 200))).blocks[0].boxes[0]
    assert cropped.x1 > plain.x1  # the same text fills more of a narrower page
    assert all(0 <= v <= 1 for v in (cropped.x0, cropped.y0, cropped.x1, cropped.y1))


# ---------------------------------------------------------------- chunks


def test_a_chunk_carries_the_boxes_of_the_blocks_it_covers() -> None:
    first, second = Box(1, 0.1, 0.1, 0.9, 0.2), Box(1, 0.1, 0.3, 0.9, 0.4)
    chunks = chunk_document(
        as_masked(
            meta=_META,
            blocks=(
                Block(BlockKind.PARAGRAPH, "alpha", 1, boxes=(first,)),
                Block(BlockKind.PARAGRAPH, "beta", 1, boxes=(second,)),
            ),
            redaction_count=0,
        )
    )
    assert [c.boxes for c in chunks] == [(first, second)]


def test_a_chunk_that_spans_two_pages_has_boxes_for_both_tagged_by_page() -> None:
    one, two = Box(1, 0.1, 0.8, 0.9, 0.9), Box(2, 0.1, 0.1, 0.9, 0.2)
    document = as_masked(
        meta=_META,
        blocks=(
            Block(BlockKind.PARAGRAPH, "end of page one", 1, boxes=(one,)),
            Block(BlockKind.PARAGRAPH, "start of page two", 2, boxes=(two,)),
        ),
        redaction_count=0,
    )
    # The chunker cuts at a page today; if a region ever covers both, the boxes of both come
    # along, each tagged with its own page.
    placed = _place(document)
    whole = _Region(0, placed[-1].end, (), 1)
    assert _region_boxes(placed, [item.end for item in placed], whole) == (one, two)


def test_a_block_split_across_chunks_gives_each_its_box_and_other_blocks_do_not_leak_in() -> None:
    wide, other = Box(1, 0.1, 0.1, 0.9, 0.5), Box(1, 0.1, 0.6, 0.9, 0.7)
    document = as_masked(
        meta=_META,
        blocks=(
            Block(BlockKind.PARAGRAPH, "word " * 60, 1, boxes=(wide,)),
            Block(BlockKind.PARAGRAPH, "closing", 1, boxes=(other,)),
        ),
        redaction_count=0,
    )
    chunks = chunk_document(document, target_chars=100, overlap_chars=0)
    assert len(chunks) > 2
    assert chunks[0].boxes == (wide,)
    assert chunks[-1].boxes == (other,)


def test_blocks_without_boxes_give_chunks_without_boxes() -> None:
    document = as_masked(
        meta=DocumentMeta(title="t", media_type="text/html"),
        blocks=(Block(BlockKind.PARAGRAPH, "plain"), Block(BlockKind.PARAGRAPH, "text")),
        redaction_count=0,
    )
    assert [c.boxes for c in chunk_document(document)] == [()]


def test_a_chunk_never_holds_more_than_the_cap() -> None:
    boxes = tuple(Box(1, 0.1, i / 2000, 0.9, i / 2000 + 0.0004) for i in range(600))
    document = as_masked(
        meta=_META,
        blocks=tuple(
            Block(BlockKind.PARAGRAPH, f"line {i}", 1, boxes=(b,)) for i, b in enumerate(boxes)
        ),
        redaction_count=0,
    )
    (chunk,) = chunk_document(document, target_chars=100_000)
    assert 0 < len(chunk.boxes) <= MAX_BOXES_PER_CHUNK


def test_two_paragraphs_on_a_page_give_two_boxes_not_one_big_rectangle() -> None:
    left, right = Box(1, 0.05, 0.1, 0.45, 0.9), Box(1, 0.55, 0.1, 0.95, 0.9)  # two columns
    document = as_masked(
        meta=_META,
        blocks=(
            Block(BlockKind.PARAGRAPH, "left column", 1, boxes=(left,)),
            Block(BlockKind.PARAGRAPH, "right column", 1, boxes=(right,)),
        ),
        redaction_count=0,
    )
    (chunk,) = chunk_document(document)
    assert chunk.boxes == (left, right)


def test_three_hundred_paragraphs_are_unioned_per_page_to_at_most_the_cap() -> None:
    blocks = tuple(
        Block(
            BlockKind.PARAGRAPH,
            f"p{i}",
            1 + i // 150,
            boxes=(Box(1 + i // 150, 0.1, (i % 150) / 200, 0.9, (i % 150) / 200 + 0.004),),
        )
        for i in range(300)
    )
    (first, second) = chunk_document(
        as_masked(meta=_META, blocks=blocks, redaction_count=0), target_chars=100_000
    )
    del second
    assert len(first.boxes) <= MAX_BOXES_PER_CHUNK


def test_over_the_cap_a_chunk_holds_one_union_box_per_page() -> None:
    blocks = tuple(
        Block(BlockKind.PARAGRAPH, f"p{i}", 1, boxes=(Box(1, 0.1, i / 400, 0.9, i / 400 + 0.002),))
        for i in range(300)
    )
    document = as_masked(meta=_META, blocks=blocks, redaction_count=0)
    (chunk,) = chunk_document(document, target_chars=100_000)
    assert chunk.boxes == (Box(1, 0.1, 0.0, 0.9, 0.7495),)


def test_a_line_without_a_box_adds_nothing_to_its_paragraph_box() -> None:
    lines = [
        ("first", (10.0, 150.0, 90.0, 160.0)),
        ("no box", None),
        ("third", (10.0, 140.0, 90.0, 150.0)),
    ]
    assert group_lines(lines) == ["first\nno box\nthird"]
    ((_, rect),) = pdfium_text._group(lines)  # pyright: ignore[reportPrivateUsage] - the union under test
    assert rect == (10.0, 140.0, 90.0, 160.0)  # the known lines, not the page
    assert pdfium_text._group([("only", None)]) == [("only", None)]  # pyright: ignore[reportPrivateUsage] - same


# ---------------------------------------------------------------- the wire


def _doc(*blocks: Block) -> ParsedDocument:
    return ParsedDocument(meta=replace(_META, page_count=2), blocks=blocks)


def test_boxes_round_trip_over_the_wire() -> None:
    box = Box(2, 0.1, 0.2, 0.3, 0.4)
    document = _doc(
        Block(BlockKind.PARAGRAPH, "x", 2, boxes=(box,)), Block(BlockKind.PARAGRAPH, "y", 1)
    )
    wire = document_to_wire(document)
    assert "boxes" not in wire["blocks"][1]  # type: ignore[index]  # reason: the wire is a plain dict
    assert document_from_wire(wire, _META) == document


_GOOD = [1, 0.1, 0.1, 0.5, 0.5]


def _dropped() -> float:
    """The `dropped_box` count on the process-wide metrics, as the metrics text shows it."""
    prefix = 'utinix_lens_quality_findings_total{finding="dropped_box"} '
    line = next(t for t in openmetrics_text().splitlines() if t.startswith(prefix))
    return float(line.removeprefix(prefix))


@pytest.mark.parametrize(
    "bad",
    [
        [1, 0.1, 0.1, 0.5],  # too short
        [1, 0.1, 0.1, 0.5, 0.5, 9],  # too long
        [1, 0.5, 0.1, 0.1, 0.5],  # inverted
        [1, 0.1, 0.1, 0.1, 0.5],  # no width
        [1, 0.1, 0.1, 1.5, 0.5],  # outside the page
        [1, -0.1, 0.1, 0.5, 0.5],
        [1, math.nan, 0.1, 0.5, 0.5],
        [1, 0.1, 0.1, math.inf, 0.5],
        [True, 0.1, 0.1, 0.5, 0.5],
        [0, 0.1, 0.1, 0.5, 0.5],  # pages count from 1
        [3, 0.1, 0.1, 0.5, 0.5],  # past the page count
        ["1", 0.1, 0.1, 0.5, 0.5],
        [1, "0.1", 0.1, 0.5, 0.5],
        "not a box",
    ],
)
def test_a_bad_box_is_dropped_and_counted_and_the_document_still_loads(bad: object) -> None:
    wire = document_to_wire(_doc(Block(BlockKind.PARAGRAPH, "x", 1)))
    wire["blocks"][0]["boxes"] = [bad, _GOOD]  # type: ignore[index]  # reason: the wire is a plain dict
    before = _dropped()
    document = document_from_wire(wire, _META)
    assert document.blocks[0].text == "x"
    assert document.blocks[0].boxes == (Box(1, 0.1, 0.1, 0.5, 0.5),)
    assert _dropped() - before == 1


def test_boxes_that_are_not_a_list_are_dropped_and_boxes_over_the_cap_are_cut() -> None:
    wire = document_to_wire(_doc(Block(BlockKind.PARAGRAPH, "x", 1)))
    wire["blocks"][0]["boxes"] = "boxes"  # type: ignore[index]  # reason: the wire is a plain dict
    assert document_from_wire(wire, _META).blocks[0].boxes == ()
    wire["blocks"][0]["boxes"] = [_GOOD] * (MAX_BOXES_PER_CHUNK + 5)  # type: ignore[index]  # reason: the wire is a plain dict
    assert len(document_from_wire(wire, _META).blocks[0].boxes) == MAX_BOXES_PER_CHUNK
