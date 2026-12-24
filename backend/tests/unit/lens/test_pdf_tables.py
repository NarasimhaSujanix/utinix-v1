"""Ruled tables in a PDF's text layer: one TABLE block per row, and flat text whenever in doubt.

Every PDF here is built in code: a content stream of rules (stroked lines or thin filled
rectangles) and text, on a 400 x 300 point page unless a test says otherwise.
"""

# pypdfium2 ships no usable type information, so pyright strict cannot see through its API.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

import json
import math
import time
from collections import Counter
from collections.abc import Callable, Sequence

import pypdfium2 as pdfium
import pytest

from utinix.lens.internal.boxes import pdf_box
from utinix.lens.internal.extractors import pdf_tables, pdfium_text
from utinix.lens.internal.extractors.pdf_tables import Grid, find_grids, page_rules
from utinix.lens.internal.extractors.pdfium_text import PdfiumTextExtractor
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument
from utinix.lens.internal.wire import document_from_wire, document_to_wire

_META = DocumentMeta(title="tariff.pdf", media_type="application/pdf")
_PAGE = (0, 0, 400, 300)
_XS = (40, 140, 240, 340)  # the rules of a three-column table, left to right
_YS = (220, 200, 180, 160)  # and of its three rows, top to bottom
_ROWS = (("Slab", "Units", "Rate"), ("A", "0-50", "1.95"), ("B", "51-100", "3.10"))
_ABOVE = "Tariff for the year"
_BELOW = "Rates are in rupees."
_PAIRED = ["Slab: A | Units: 0-50 | Rate: 1.95", "Slab: B | Units: 51-100 | Rate: 3.10"]


# ------------------------------------------------------------------------------ building


def _pdf(
    *pages: str,
    rotate: int = 0,
    mediabox: tuple[int, int, int, int] = _PAGE,
    cropbox: tuple[int, int, int, int] | None = None,
) -> bytes:
    """A PDF whose pages draw the given content streams, text in Helvetica (not embedded)."""
    bodies: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    kids: list[str] = []
    for index, content in enumerate(pages):
        page_id, content_id = 4 + 2 * index, 5 + 2 * index
        kids.append(f"{page_id} 0 R")
        stream = content.encode("latin-1")
        bodies[content_id] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
        bodies[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [{' '.join(map(str, mediabox))}]"
            f" /Rotate {rotate}"
            + (f" /CropBox [{' '.join(map(str, cropbox))}]" if cropbox else "")
            + f" /Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("latin-1")
    bodies[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode("latin-1")
    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for number in sorted(bodies):
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, bodies[number])
    xref, size = len(out), max(bodies) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        out += b"%010d 00000 n \n" % offsets[number]
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref)
    return bytes(out)


def _show(x: float, y: float, text: str, size: int = 10) -> str:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size} Tf {x} {y} Td ({escaped}) Tj ET"


def _stroke(*segments: tuple[float, float, float, float]) -> str:
    """Each (x0, y0, x1, y1) as one stroked line."""
    return " ".join(f"{x0} {y0} m {x1} {y1} l S" for x0, y0, x1, y1 in segments)


def _rules(xs: Sequence[float], ys: Sequence[float]) -> str:
    """A full grid: one stroked line along every x and every y."""
    return _stroke(
        *((xs[0], y, xs[-1], y) for y in ys),
        *((x, ys[-1], x, ys[0]) for x in xs),
    )


def _bars(xs: Sequence[float], ys: Sequence[float]) -> str:
    """The same grid with every rule a thin filled rectangle, as many producers draw them."""
    level = [f"{xs[0]} {y - 0.4} {xs[-1] - xs[0]} 0.8 re f" for y in ys]
    upright = [f"{x - 0.4} {ys[-1]} 0.8 {ys[0] - ys[-1]} re f" for x in xs]
    return " ".join(level + upright)


def _boxes(xs: Sequence[float], ys: Sequence[float]) -> str:
    """The same grid drawn cell by cell, each cell a stroked rectangle."""
    return " ".join(
        f"{xs[c]} {ys[r + 1]} {xs[c + 1] - xs[c]} {ys[r] - ys[r + 1]} re S"
        for r in range(len(ys) - 1)
        for c in range(len(xs) - 1)
    )


def _cells(xs: Sequence[float], ys: Sequence[float], rows: Sequence[Sequence[str]]) -> str:
    """Each cell's text, set 4 points in from its left rule and 14 under its top rule."""
    return " ".join(
        _show(xs[c] + 4, ys[r] - 14, text)
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
        if text
    )


def _table_page(rules: str | None = None, rows: Sequence[Sequence[str]] = _ROWS) -> str:
    """A line of text, the three-column table, and a line of text under it."""
    drawn = _rules(_XS, _YS) if rules is None else rules
    return " ".join([_show(40, 260, _ABOVE), drawn, _cells(_XS, _YS, rows), _show(40, 120, _BELOW)])


def _parse(payload: bytes) -> ParsedDocument:
    return PdfiumTextExtractor().parse(payload, _META)


def _flat(payload: bytes) -> ParsedDocument:
    """The document as the extractor reads it with the table finder off: what it gave before."""
    return PdfiumTextExtractor(tables=False).parse(payload, _META)


def _tables(document: ParsedDocument) -> list[str]:
    return [block.text for block in document.blocks if block.kind is BlockKind.TABLE]


def _words(document: ParsedDocument) -> Counter[str]:
    """The words of a document, a row's `|` left out and a label counted without its colon."""
    words = (word.rstrip(":") for block in document.blocks for word in block.text.split())
    return Counter(word for word in words if word and word != "|")


def _grids(payload: bytes) -> list[Grid]:
    document = pdfium.PdfDocument(payload)
    try:
        page = document[0]
        try:
            return pdf_tables.page_grids(page)
        finally:
            page.close()
    finally:
        document.close()


# ---------------------------------------------------------------------------- the table


def test_a_ruled_table_gives_one_block_per_row_with_each_value_beside_its_header() -> None:
    document = _parse(_pdf(_table_page()))
    assert [(block.kind, block.text, block.page) for block in document.blocks] == [
        (BlockKind.PARAGRAPH, _ABOVE, 1),
        (BlockKind.TABLE, _PAIRED[0], 1),
        (BlockKind.TABLE, _PAIRED[1], 1),
        (BlockKind.PARAGRAPH, _BELOW, 1),
    ]


def test_a_row_block_carries_the_box_of_its_row() -> None:
    first, second = (b for b in _parse(_pdf(_table_page())).blocks if b.kind is BlockKind.TABLE)
    assert first.boxes == (pdf_box(1, (40, 180, 340, 200), _PAGE, 0),)
    assert second.boxes == (pdf_box(1, (40, 160, 340, 180), _PAGE, 0),)
    (box,) = first.boxes
    assert (box.x0, box.x1) == (0.1, 0.85)
    assert (box.y0, box.y1) == (pytest.approx(1 / 3, abs=1e-4), 0.4)


def test_the_digits_of_a_cell_are_the_text_layers_own() -> None:
    rows = (("Meter", "Reading", "Amount"), ("0012", "1,87,000.50", "3.10"), ("7", "-4.5%", "(12)"))
    tables = _tables(_parse(_pdf(_table_page(rows=rows))))
    assert tables == [
        "Meter: 0012 | Reading: 1,87,000.50 | Amount: 3.10",
        "Meter: 7 | Reading: -4.5% | Amount: (12)",
    ]


def test_with_the_finder_off_a_table_is_the_flat_lines_it_was() -> None:
    document = _flat(_pdf(_table_page()))
    assert {block.kind for block in document.blocks} == {BlockKind.PARAGRAPH}
    assert "Slab Units Rate" in document.text()
    assert "A 0-50 1.95" in document.text()


def test_text_outside_the_table_is_what_the_flat_reader_gives_in_the_same_order() -> None:
    document = _parse(_pdf(_table_page()))
    alone = _parse(_pdf(f"{_show(40, 260, _ABOVE)} {_show(40, 120, _BELOW)}"))
    assert [b for b in document.blocks if b.kind is not BlockKind.TABLE] == list(alone.blocks)
    assert document.blocks[0] == alone.blocks[0]
    assert document.blocks[-1] == alone.blocks[-1]


def test_no_word_of_the_page_is_lost_and_only_header_labels_are_added() -> None:
    payload = _pdf(_table_page())
    before, after = _words(_flat(payload)), _words(_parse(payload))
    assert not before - after
    assert after - before == Counter(["Slab", "Units", "Rate"])  # the header, once more a row


@pytest.mark.parametrize("draw", [_bars, _boxes])
def test_rules_drawn_as_filled_rectangles_or_cell_by_cell_are_the_same_table(
    draw: Callable[[Sequence[float], Sequence[float]], str],
) -> None:
    document = _parse(_pdf(_table_page(draw(_XS, _YS))))
    assert _tables(document) == _PAIRED
    assert document.blocks[0].text == _ABOVE
    assert document.blocks[-1].text == _BELOW


def test_a_double_rule_and_an_empty_band_do_not_make_rows_or_columns() -> None:
    doubled = _rules((40, 42, 140, 240, 340), (220, 218, 200, 180, 160, 150))
    assert _tables(_parse(_pdf(_table_page(doubled)))) == _PAIRED


def test_a_cell_with_two_lines_keeps_both_joined_as_a_paragraph_is() -> None:
    xs, ys = (40, 200, 360), (240, 200, 160)
    text = " ".join(
        [
            _show(44, 226, "Clause"),
            _show(204, 226, "Meaning"),
            _show(44, 186, "Contracted"),
            _show(44, 174, "load"),
            _show(204, 186, "The load agreed"),
            _show(204, 174, "in kW."),
        ]
    )
    (row,) = _tables(_parse(_pdf(f"{_rules(xs, ys)} {text}")))
    assert row == "Clause: Contracted\nload | Meaning: The load agreed\nin kW."


def test_each_page_of_a_continued_table_is_its_own_table() -> None:
    document = _parse(_pdf(_table_page(), _table_page()))
    assert [(b.text, b.page) for b in document.blocks if b.kind is BlockKind.TABLE] == [
        (_PAIRED[0], 1),
        (_PAIRED[1], 1),
        (_PAIRED[0], 2),
        (_PAIRED[1], 2),
    ]
    assert {box.page for b in document.blocks if b.page == 2 for box in b.boxes} == {2}


def test_two_tables_on_a_page_are_two_tables_each_where_its_text_was() -> None:
    low = (130, 110, 90)
    second = (("Zone", "Applies"), ("North", "Yes"))
    page = " ".join(
        [
            _rules(_XS, _YS),
            _cells(_XS, _YS, _ROWS),
            _show(40, 140, "Zones"),
            _rules((40, 140, 240), low),
            _cells((40, 140, 240), low, second),
        ]
    )
    document = _parse(_pdf(page))
    assert [(b.kind, b.text) for b in document.blocks] == [
        (BlockKind.TABLE, _PAIRED[0]),
        (BlockKind.TABLE, _PAIRED[1]),
        (BlockKind.PARAGRAPH, "Zones"),
        (BlockKind.TABLE, "Zone: North | Applies: Yes"),
    ]


def test_two_tables_side_by_side_share_text_lines_and_are_still_two_tables() -> None:
    left, right, ys = (20, 80, 140), (220, 290, 380), (220, 200, 180)
    page = " ".join(
        [
            _rules(left, ys),
            _rules(right, ys),
            _cells(left, ys, (("Slab", "Rate"), ("A", "1.95"))),
            _cells(right, ys, (("Zone", "Applies"), ("North", "Yes"))),
            _show(150, 186, "see note"),  # between the tables, on the line of their rows
        ]
    )
    document = _parse(_pdf(page))
    assert _tables(document) == ["Slab: A | Rate: 1.95", "Zone: North | Applies: Yes"]
    assert [b.text for b in document.blocks if b.kind is BlockKind.PARAGRAPH] == ["see note"]
    assert not _words(_flat(_pdf(page))) - _words(document)


def test_a_label_and_value_table_reads_as_label_value_lines() -> None:
    xs, ys = (40, 180, 340), (220, 200, 180, 160)
    rows = (("Consumer No:", "4411"), ("Category", "LT-1 Domestic"), ("Load", "2 kW"))
    document = _parse(_pdf(f"{_rules(xs, ys)} {_cells(xs, ys, rows)}"))
    assert _tables(document) == ["Consumer No: 4411", "Category: LT-1 Domestic", "Load: 2 kW"]
    assert [block.boxes for block in document.blocks] == [
        (pdf_box(1, (40, low, 340, low + 20), _PAGE, 0),) for low in (200, 180, 160)
    ]


def test_a_label_that_ends_in_more_than_a_colon_is_written_as_it_stands() -> None:
    xs, ys = (40, 180, 340), (220, 200, 180)
    rows = (("Consumer No :-", "4411"), ("Sanctioned load", "2 kW"))
    payload = _pdf(f"{_rules(xs, ys)} {_cells(xs, ys, rows)}")
    assert _tables(_parse(payload)) == ["Consumer No :- 4411", "Sanctioned load: 2 kW"]


def test_a_header_that_ends_in_more_than_a_colon_keeps_the_page_flat() -> None:
    # `Rate :-` would be rendered `Rate: 1.95`: the dash would be gone.
    rows = (("Slab", "Units", "Rate :-"), ("A", "0-50", "1.95"), ("B", "51-100", "3.10"))
    payload = _pdf(_table_page(rows=rows))
    assert _parse(payload) == _flat(payload)


# ------------------------------------------------------------------------- merged cells


def test_a_group_header_over_sub_headers_is_stacked_into_each_column_label() -> None:
    # "Slab" runs down two header rows; "Charge" runs across two columns over "Energy", "Fixed".
    ys = (240, 220, 200, 180)
    rules = _stroke(
        (40, 240, 340, 240),
        (140, 220, 340, 220),  # no rule under "Slab"
        (40, 200, 340, 200),
        (40, 180, 340, 180),
        (40, 180, 40, 240),
        (140, 180, 140, 240),
        (240, 180, 240, 220),  # no rule through "Charge"
        (340, 180, 340, 240),
    )
    rows = (("", "Charge", ""), ("Slab", "Energy", "Fixed"), ("A", "1.95", "40"))
    document = _parse(_pdf(f"{rules} {_cells(_XS, ys, rows)}"))
    assert _tables(document) == ["Slab: A | Charge Energy: 1.95 | Charge Fixed: 40"]


def test_a_cell_merged_down_two_rows_is_repeated_on_each_of_them() -> None:
    rules = _stroke(
        (40, 220, 340, 220),
        (40, 200, 340, 200),
        (140, 180, 340, 180),  # no rule through "Domestic"
        (40, 160, 340, 160),
        *((x, 160, x, 220) for x in _XS),
    )
    rows = (("Category", "Slab", "Rate"), ("Domestic", "0-50", "1.95"), ("", "51-100", "3.10"))
    document = _parse(_pdf(f"{rules} {_cells(_XS, _YS, rows)}"))
    assert _tables(document) == [
        "Category: Domestic | Slab: 0-50 | Rate: 1.95",
        "Category: Domestic | Slab: 51-100 | Rate: 3.10",
    ]
    grid = _grids(_pdf(rules))[0]
    assert sorted((ix1 - ix0) * (iy1 - iy0) for ix0, iy0, ix1, iy1 in grid.spans).count(2) == 1


def test_a_table_with_no_rule_down_its_sides_is_closed_by_its_level_rules() -> None:
    # Only the header row is boxed; the body rows have level rules and inner uprights.
    rules = _stroke(
        *((40, y, 340, y) for y in _YS),
        (40, 200, 40, 220),
        (340, 200, 340, 220),
        (140, 160, 140, 220),
        (240, 160, 240, 220),
    )
    assert _tables(_parse(_pdf(_table_page(rules)))) == _PAIRED
    # With no upright at the sides at all, the ends of the level rules are the sides.
    inner = _stroke(*((40, y, 340, y) for y in _YS), (140, 160, 140, 220), (240, 160, 240, 220))
    assert _tables(_parse(_pdf(_table_page(inner)))) == _PAIRED


# A header row set between two level rules with no rule between its cells: the uprights
# stand only in the body rows.
_BODY_UPRIGHTS = ((140, 160, 140, 200), (240, 160, 240, 200))
_OPEN_HEADER = _stroke(*((40, y, 340, y) for y in _YS), *_BODY_UPRIGHTS)


def test_a_header_row_with_no_rule_between_its_cells_is_still_the_header() -> None:
    document = _parse(_pdf(_table_page(_OPEN_HEADER)))
    assert [(block.kind, block.text) for block in document.blocks] == [
        (BlockKind.PARAGRAPH, _ABOVE),
        (BlockKind.TABLE, _PAIRED[0]),
        (BlockKind.TABLE, _PAIRED[1]),
        (BlockKind.PARAGRAPH, _BELOW),
    ]
    first = document.blocks[1]
    assert first.boxes == (pdf_box(1, (40, 180, 340, 200), _PAGE, 0),)
    # The same with the body boxed at its sides.
    boxed = _stroke(
        *((40, y, 340, y) for y in _YS), *_BODY_UPRIGHTS, (40, 160, 40, 200), (340, 160, 340, 200)
    )
    assert _tables(_parse(_pdf(_table_page(boxed)))) == _PAIRED


def test_a_header_band_adds_no_word_and_loses_none() -> None:
    payload = _pdf(_table_page(_OPEN_HEADER))
    before, after = _words(_flat(payload)), _words(_parse(payload))
    assert not before - after
    assert after - before == Counter(["Slab", "Units", "Rate"])


@pytest.mark.parametrize(
    "title",
    [
        _show(44, 206, "Slab rates for the domestic category"),  # runs across the column lines
        _show(118, 206, "Slab rates"),  # a column line falls on the space between two words
        _show(44, 206, "Slab rates"),  # all of it in one column
        # Words set wide apart, a column line in one of the gaps: a gap like the others.
        "BT /F1 10 Tf 8 Tw 88 206 Td (Low slab rates) Tj ET",
    ],
)
def test_a_title_in_the_band_over_a_table_stays_flat_text(title: str) -> None:
    body = _cells(_XS, _YS[1:], _ROWS)
    rules = _stroke(*((40, y, 340, y) for y in (220, 200, 180, 160, 140)), *_three_row_uprights())
    payload = _pdf(f"{rules} {title} {_show(40, 100, _BELOW)} {body}")
    document = _parse(payload)
    assert _tables(document) == _PAIRED
    assert document.blocks[0].kind is BlockKind.PARAGRAPH
    assert document.blocks[0].text.endswith(("category", "slab rates", "Slab rates"))
    assert not _words(_flat(payload)) - _words(document)


def _three_row_uprights() -> tuple[tuple[float, float, float, float], ...]:
    return ((140, 140, 140, 200), (240, 140, 240, 200))


def test_a_band_under_the_table_is_not_taken_as_a_row() -> None:
    # Only the header side is looked at: a ruled-off line under a table is more often a note.
    rules = _stroke(
        *((40, y, 340, y) for y in (*_YS, 140)), (140, 160, 140, 220), (240, 160, 240, 220)
    )
    under = f"{_show(44, 146, 'Total')} {_show(244, 146, '5.05')}"
    document = _parse(_pdf(f"{_table_page(rules)} {under}"))
    assert _tables(document) == _PAIRED
    assert "Total 5.05" in [b.text for b in document.blocks if b.kind is BlockKind.PARAGRAPH]


# --------------------------------------------------------------------- turned pages, crop


@pytest.mark.parametrize(
    ("rotate", "mediabox", "turn"),
    [
        (90, (0, 0, 300, 400), "0 1 -1 0 300 0 cm"),
        (180, (0, 0, 400, 300), "-1 0 0 -1 400 300 cm"),
        (270, (0, 0, 300, 400), "0 -1 1 0 0 400 cm"),
    ],
)
def test_a_table_on_a_turned_page_reads_the_same_and_its_boxes_are_as_displayed(
    rotate: int, mediabox: tuple[int, int, int, int], turn: str
) -> None:
    upright = _parse(_pdf(_table_page()))
    turned = _parse(_pdf(f"q {turn} {_table_page()} Q", rotate=rotate, mediabox=mediabox))
    assert _tables(turned) == _PAIRED
    rows = [b for b in turned.blocks if b.kind is BlockKind.TABLE]
    expected = [b for b in upright.blocks if b.kind is BlockKind.TABLE]
    for row, same in zip(rows, expected, strict=True):
        (box,), (wanted,) = row.boxes, same.boxes
        assert (box.x0, box.y0, box.x1, box.y1) == pytest.approx(
            (wanted.x0, wanted.y0, wanted.x1, wanted.y1), abs=1e-3
        )
    assert not _words(upright) - _words(turned)


@pytest.mark.parametrize(
    ("rotate", "mediabox", "turn"),
    [
        (90, (0, 0, 300, 400), "0 1 -1 0 300 0 cm"),
        (180, (0, 0, 400, 300), "-1 0 0 -1 400 300 cm"),
        (270, (0, 0, 300, 400), "0 -1 1 0 0 400 cm"),
    ],
)
def test_a_header_band_is_found_on_the_side_a_turned_page_shows_on_top(
    rotate: int, mediabox: tuple[int, int, int, int], turn: str
) -> None:
    page = f"q {turn} {_table_page(_OPEN_HEADER)} Q"
    assert _tables(_parse(_pdf(page, rotate=rotate, mediabox=mediabox))) == _PAIRED


def test_a_table_drawn_on_its_side_has_its_rows_along_the_text() -> None:
    sideways = _pdf(f"q 0 1 -1 0 300 0 cm {_table_page()} Q", mediabox=(0, 0, 300, 400))
    assert _tables(_parse(sideways)) == _PAIRED


def test_the_crop_box_places_the_row_boxes() -> None:
    crop = (20, 100, 380, 280)
    rows = [
        b for b in _parse(_pdf(_table_page(), cropbox=crop)).blocks if b.kind is BlockKind.TABLE
    ]
    assert [row.text for row in rows] == _PAIRED
    assert rows[0].boxes == (pdf_box(1, (40, 180, 340, 200), crop, 0),)


# --------------------------------------------------------------------------- not tables


def _framed(*frames: str) -> str:
    return " ".join([*frames, _show(60, 200, "Notice to consumers"), _show(60, 150, _BELOW)])


@pytest.mark.parametrize(
    "page",
    [
        _framed("50 190 200 24 re S"),  # one box around a line
        _framed("5 5 390 290 re S"),  # a page border
        _framed("60 197 m 170 197 l S"),  # an underline
        _framed("5 5 390 290 re S 5 180 m 395 180 l S"),  # a border and one rule across it
        _framed("5 5 390 290 re S 200 5 m 200 295 l S"),  # a border and one rule down it
        _framed(_rules((40, 140, 240), (290, 280, 270))),  # a grid with no text in it
        _framed(_rules((40, 140, 240, 340), (210, 190))),  # one row of boxes, text in one
    ],
)
def test_a_frame_a_border_or_an_underline_is_not_a_table(page: str) -> None:
    payload = _pdf(page)
    document = _parse(payload)
    assert not _tables(document)
    assert document == _flat(payload)


def test_a_chart_of_level_lines_off_one_axis_is_not_a_table() -> None:
    # Grid lines to the right of an axis, with labels in the plot: nothing is closed.
    lines = _stroke((60, 100, 60, 240), *((60, y, 340, y) for y in (120, 160, 200, 240)))
    payload = _pdf(f"{lines} {_show(80, 130, 'low 12')} {_show(200, 170, 'high 40')}")
    assert _parse(payload) == _flat(payload)


# ------------------------------------------------------------------ doubtful: read flat


def _doubtful(case: str) -> str:
    extra = {
        # a word drawn across the rule between two cells
        "straddles": _show(120, 186, "continued"),
        # a value that touches the next cell's value with no space between them
        "no gap": _show(228, 166, "kW") + " " + _show(241, 166, "h"),
        # a word that starts outside the table and runs in across its frame
        "runs in": _show(14, 186, "overhanging"),
    }[case]
    return f"{_table_page()} {extra}"


@pytest.mark.parametrize("case", ["straddles", "no gap", "runs in"])
def test_text_that_does_not_sit_in_one_cell_leaves_the_page_flat_with_no_text_lost(
    case: str,
) -> None:
    payload = _pdf(_doubtful(case))
    document = _parse(payload)
    assert not _tables(document)
    assert document == _flat(payload)


def test_a_header_over_a_column_with_no_value_keeps_the_page_flat() -> None:
    # Rendered as rows, "Remarks" would appear nowhere: every row omits its blank cell.
    rows = (("Slab", "Rate", "Remarks"), ("A", "1.95", ""), ("B", "3.10", ""))
    payload = _pdf(_table_page(rows=rows))
    document = _parse(payload)
    assert document == _flat(payload)
    assert "Remarks" in document.text()


def test_a_grid_with_a_side_half_ruled_is_not_a_table() -> None:
    # The rule between the first two columns stops halfway down the middle row.
    rules = _stroke(
        *((40, y, 340, y) for y in _YS),
        (40, 160, 40, 220),
        (140, 190, 140, 220),
        (240, 160, 240, 220),
        (340, 160, 340, 220),
    )
    payload = _pdf(_table_page(rules))
    assert _parse(payload) == _flat(payload)


def test_a_table_inside_another_grids_box_is_left_flat() -> None:
    inner = f"{_rules(_XS, _YS)} {_cells(_XS, _YS, _ROWS)}"
    outer = _rules((10, 30, 390), (290, 270, 100))  # two rows, two columns, around it
    payload = _pdf(f"{outer} {inner} {_show(14, 276, 'No')} {_show(40, 276, 'Schedule')}")
    document = _parse(payload)
    assert document == _flat(payload)


def test_a_note_beside_a_row_stays_flat_and_the_table_is_kept() -> None:
    # Drawn straight after its row, the note comes from PDFium on the row's own line. The line
    # is cut at the white space between them: the row goes to the table, the note stays flat.
    page = " ".join(
        [
            _show(40, 260, _ABOVE),
            _rules(_XS, _YS),
            _cells(_XS, _YS, _ROWS[:2]),
            _show(350, 186, "see 4.2"),
            _cells(_XS, _YS[2:], _ROWS[2:]),
            _show(40, 120, _BELOW),
        ]
    )
    payload = _pdf(page)
    assert "A 0-50 1.95 see 4.2" in _flat(payload).text()
    document = _parse(payload)
    assert [(b.kind, b.text) for b in document.blocks] == [
        (BlockKind.PARAGRAPH, _ABOVE),
        (BlockKind.TABLE, _PAIRED[0]),
        (BlockKind.TABLE, _PAIRED[1]),
        (BlockKind.PARAGRAPH, "see 4.2"),
        (BlockKind.PARAGRAPH, _BELOW),
    ]
    assert _words(_flat(payload)) == _words(document) - Counter(["Slab", "Units", "Rate"])


def test_one_doubtful_table_does_not_take_the_other_with_it() -> None:
    low = (100, 80, 60)
    page = " ".join(
        [
            _doubtful("straddles"),
            _rules((40, 140, 240), low),
            _cells((40, 140, 240), low, (("Zone", "Applies"), ("North", "Yes"))),
        ]
    )
    payload = _pdf(page)
    document = _parse(payload)
    assert _tables(document) == ["Zone: North | Applies: Yes"]
    assert not _words(_flat(payload)) - _words(document)
    assert "continued" in document.text()


# ----------------------------------------------------------------------- hostile input


@pytest.mark.parametrize(
    ("cap", "value"),
    [
        ("MAX_OBJECTS", 5),
        ("MAX_PATHS", 3),
        ("MAX_SEGMENTS", 6),
        ("MAX_PATH_SEGMENTS", 1),
        ("MAX_RULE_PIECES", 3),
        ("MAX_RULES", 5),
        ("MAX_TABLES", 0),
        ("MAX_CELLS", 8),
        ("MAX_SIDE", 2),
        ("MAX_CELL_LINES", 0),
    ],
)
def test_over_a_cap_the_page_has_no_tables_and_is_read_flat(
    cap: str, value: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _pdf(_table_page())
    flat = _flat(payload)
    monkeypatch.setattr(pdf_tables, cap, value)
    assert _parse(payload) == flat


def test_a_page_of_many_rules_is_refused_quickly_not_searched() -> None:
    # 160 x 160 crossing rules would be 25,281 cells: over the cap, so no cell is looked at.
    xs = [20 + 2.25 * i for i in range(160)]
    ys = [290 - 1.75 * i for i in range(160)]
    payload = _pdf(f"{_rules(xs, ys)} {_show(40, 120, _BELOW)}")
    started = time.monotonic()
    document = _parse(payload)
    assert time.monotonic() - started < 5.0
    assert [block.text for block in document.blocks] == [_BELOW]


def test_many_small_shapes_cost_no_more_than_their_count() -> None:
    squares = " ".join(f"{10 + i % 190 * 2} {10 + i // 190 * 2} 1 1 re f" for i in range(15_000))
    started = time.monotonic()
    document = _parse(_pdf(f"{squares} {_table_page()}"))
    assert time.monotonic() - started < 5.0
    assert _tables(document) == _PAIRED


def test_a_coordinate_that_is_not_finite_gives_no_table() -> None:
    huge = "9" * 60  # PDFium reads this as an infinite coordinate
    payload = _pdf(f"{huge} 10 m 50 10 l S {_table_page()}")
    document = pdfium.PdfDocument(payload)
    try:
        page = document[0]
        try:
            assert page_rules(page) is None
        finally:
            page.close()
    finally:
        document.close()
    assert _parse(payload) == _flat(payload)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rules_with_a_coordinate_that_is_not_finite_draw_no_grid(bad: float) -> None:
    level = [(float(y), 40.0, 340.0) for y in _YS]
    upright = [(float(x), 160.0, 220.0) for x in _XS]
    assert len(find_grids(level, upright)) == 1
    assert find_grids([*level, (bad, 40.0, 340.0)], upright) == []
    assert find_grids(level, [*upright, (100.0, 160.0, bad)]) == []


@pytest.mark.parametrize(
    "error",
    [
        pdfium.PdfiumError("x"),
        ValueError("x"),
        ZeroDivisionError("x"),
        OverflowError("x"),
        KeyError("x"),
        IndexError("x"),
        TypeError("x"),
        AttributeError("x"),
        IngestionError(FailureReason.TOO_LARGE, "table_output_too_large"),
    ],
)
@pytest.mark.parametrize("stage", ["page_grids", "lay_out", "table_blocks"])
def test_an_error_inside_the_finder_reads_the_page_flat_and_never_fails_the_document(
    stage: str, error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _pdf(_table_page())
    flat = _flat(payload)

    def fail(*_args: object, **_kwargs: object) -> object:
        raise error

    monkeypatch.setattr(pdfium_text, stage, fail)
    assert _parse(payload) == flat


def test_tables_that_would_render_past_the_page_allowance_leave_the_page_flat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _pdf(_table_page())
    flat = _flat(payload)

    def ten(_chars: int) -> int:
        return 10

    monkeypatch.setattr("utinix.lens.internal.docir.output_limit", ten)
    assert _parse(payload) == flat


# -------------------------------------------------------------------------- pure grids


def _lattice(xs: Sequence[float], ys: Sequence[float]) -> tuple[list[pdf_tables.Rule], ...]:
    level = [(float(y), float(xs[0]), float(xs[-1])) for y in ys]
    upright = [(float(x), float(min(ys)), float(max(ys))) for x in xs]
    return level, upright


def test_a_full_lattice_is_one_grid_with_one_cell_per_box() -> None:
    (grid,) = find_grids(*_lattice(_XS, _YS))
    assert grid.xs == (40.0, 140.0, 240.0, 340.0)
    assert grid.ys == (160.0, 180.0, 200.0, 220.0)
    assert len(grid.spans) == 9
    assert sorted(cell for row in grid.region for cell in row) == list(range(9))


def test_rules_drawn_in_pieces_join_and_dashes_do_not() -> None:
    level, upright = _lattice(_XS, _YS)
    pieces = [(y, x, x + 100.5) for y, _, _ in level for x in (40.0, 140.0, 240.0)]
    assert len(find_grids(pieces, upright)) == 1
    dashes = [(y, 40.0 + 6 * i, 43.0 + 6 * i) for y, _, _ in level for i in range(50)]
    assert find_grids(dashes, upright) == []


def test_a_rule_past_the_grid_with_nothing_between_is_offered_as_a_band() -> None:
    level, upright = _lattice(_XS, _YS[1:])  # the body, from 160 to 200
    none = (None, None, None, None)
    (grid,) = find_grids([*level, (220.0, 40.0, 340.0)], upright)
    assert grid.bands == (None, None, None, 220.0)
    assert grid.ys == (160.0, 180.0, 200.0)  # the band is only offered: the text decides
    (shorter,) = find_grids([*level, (220.0, 40.0, 300.0)], upright)
    assert shorter.bands == none
    (far,) = find_grids([*level, (250.0, 40.0, 340.0)], upright)  # past twice the tallest row
    assert far.bands == none
    (crossed,) = find_grids([*level, (220.0, 40.0, 340.0)], [*upright, (190.0, 203.0, 217.0)])
    assert crossed.bands == none
    (nearer,) = find_grids([*level, (220.0, 40.0, 340.0), (210.0, 100.0, 200.0)], upright)
    assert nearer.bands == none  # something else is ruled between the two


def test_a_band_between_two_grids_belongs_to_neither() -> None:
    one, other = _lattice(_XS, _YS[1:]), _lattice(_XS, (260, 240, 225))
    grids = find_grids(one[0] + other[0], one[1] + other[1])
    assert len(grids) == 2
    assert all(grid.bands == (None, None, None, None) for grid in grids)


def test_two_grids_that_overlap_are_both_dropped() -> None:
    one, around = _lattice(_XS, _YS), _lattice((10, 30, 390), (290, 270, 100))
    assert len(find_grids(*one)) == 1
    assert len(find_grids(*around)) == 1
    assert find_grids(one[0] + around[0], one[1] + around[1]) == []


def test_boxes_joined_by_connectors_are_not_a_table() -> None:
    # Two far-apart boxes with a line between them: closed cells cover little of the area.
    level = [
        (200.0, 40.0, 100.0),
        (180.0, 40.0, 100.0),
        (120.0, 280.0, 340.0),
        (100.0, 280.0, 340.0),
    ]
    upright = [
        (40.0, 180.0, 200.0),
        (100.0, 180.0, 200.0),
        (280.0, 100.0, 120.0),
        (340.0, 100.0, 120.0),
    ]
    connector_level, connector_upright = (190.0, 100.0, 310.0), (310.0, 120.0, 190.0)
    assert find_grids([*level, connector_level], [*upright, connector_upright]) == []


# ----------------------------------------------------------------------------- the wire


def test_table_rows_and_their_boxes_survive_the_sandbox_wire() -> None:
    document = _parse(_pdf(_table_page()))
    wire = json.loads(json.dumps(document_to_wire(document)))
    back = document_from_wire(wire, _META)
    assert back.blocks == document.blocks
    rows = [block for block in back.blocks if block.kind is BlockKind.TABLE]
    assert [row.text for row in rows] == _PAIRED
    assert all(isinstance(row, Block) and len(row.boxes) == 1 for row in rows)
