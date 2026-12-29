"""OCR replies, made into DocIR.

Two readers, two reply shapes, one output:

- the page-level vision model (PaddleOCR-VL) returns a page as labelled regions in reading
  order, tables as HTML. `parse_paddleocr_vl` reads that reply; its shape was checked against
  64 real pages (`lens/ocr_lab`).
- line OCR (PP-OCRv5) returns text lines with boxes and scores, in no useful order and with no
  layout. `parse_paddleocr_lines` reads that reply and `group_lines` puts the lines in reading
  order and joins them into paragraphs.

Everything a reader sends is untrusted: it is a model's output about a hostile file. A reply
is validated by hand (types, counts, sizes), a table's HTML is read by the standard library's
tokenizer and never rendered, and a reply that is not the agreed shape raises `OcrReplyError`,
which the ladder treats as that reader failing on that page.

OCR text is emitted FLAT: no heading levels, no breadcrumbs. A vision model sees that a line
is set large; it does not know the line is clause 3.2 of an order. The structure stage works
that out from clause numbers, the same way for an OCR'd page as for a text layer, so a
document that is part scanned comes out with one outline and not two.

Nothing here logs, and no error carries text from a reply (I-1).
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Final, cast

from utinix.lens.internal.docir import MAX_TABLE_COLUMNS, DocBlock, DocKind, DocTable
from utinix.lens.internal.extractors.rows import MAX_HEADER_ROWS, subheader_rows
from utinix.lens.internal.model import PageRoute
from utinix.lens.internal.ocr_marks import drop_marks
from utinix.lens.internal.wire import INT4_MAX
from utinix.lens.ports import MAX_OCR_REGIONS, OcrPage, OcrRegion

MAX_REGION_CHARS: Final = 1024 * 1024
MAX_PAGE_CHARS: Final = 4 * 1024 * 1024
MAX_IMAGE_SIDE: Final = 100_000  # pixels; far beyond any rendered page
MAX_TABLE_ROWS: Final = 5_000
MAX_TABLE_CELLS: Final = 200_000
MAX_SPAN: Final = 512
MAX_TABLE_CHARS: Final = 4 * 1024 * 1024
_GRID_FLOOR: Final = 64 * 1024
_GRID_RATIO: Final = 64
"""The size of a table's grid once its spans are expanded: the text of every cell, and one more
per cell. A span repeats its cell's text in every cell it covers, so a reply of a few kilobytes
can describe a grid of hundreds of megabytes; whatever renders or compares the cells would then
build that text. A page's tables share one budget of this size (`docir_blocks`): a real page
holds a few kilobytes of text, and a table past the budget is refused as `table_shape`."""

LINE_LABEL: Final = "line"
TABLE_LABEL: Final = "table"

_LABEL: Final = re.compile(r"[^a-z0-9]+")
# A tag holds no `<`: the scan for one stops at the next `<`, so a run of them with no `>` is
# read once and not once per `<`, and text after a stray `<` is not taken for a tag.
_TAG: Final = re.compile(r"<[^<>]{0,2000}>")

# The reader's layout labels (PP-DocLayout), folded to DocIR kinds. A label that is not here is
# a paragraph: text is never dropped because a model release named a region something new.
_KINDS: Final[dict[str, DocKind]] = {
    "doc_title": DocKind.TITLE,
    "paragraph_title": DocKind.HEADING,
    "table": DocKind.TABLE,
    "header": DocKind.HEADER,
    "header_image": DocKind.HEADER,
    "footer": DocKind.FOOTER,
    "footer_image": DocKind.FOOTER,
    "number": DocKind.FOOTER,  # the page number
    "figure_title": DocKind.FIGURE,
    "chart_title": DocKind.FIGURE,
    "table_title": DocKind.FIGURE,
    "vision_footnote": DocKind.FIGURE,
    "image": DocKind.FIGURE,
    "chart": DocKind.FIGURE,
    "seal": DocKind.FIGURE,
}
# The layout labels that are plain text. With the keys above these are every label kept as
# it is; `OcrRegion.label` is in a repr, so no other string from a reply may reach it (I-1).
_TEXT_LABELS: Final = frozenset(
    {
        "text",
        "content",
        "abstract",
        "algorithm",
        "aside_text",
        "vertical_text",
        "footnote",
        "reference",
        "reference_content",
        "display_formula",
        "inline_formula",
        "formula_number",
    }
)


class OcrReplyError(ValueError):
    """An OCR reader's reply is not the agreed shape. The message names the part, never text."""


def _bad(what: str) -> OcrReplyError:
    return OcrReplyError(f"ocr reply: bad {what}")


def _mapping(obj: object, what: str) -> dict[str, object]:
    if not isinstance(obj, dict):
        raise _bad(what)
    return cast("dict[str, object]", obj)


def _list(obj: object, what: str, limit: int = MAX_OCR_REGIONS) -> list[object]:
    if not isinstance(obj, list) or len(cast("list[object]", obj)) > limit:
        raise _bad(what)
    return cast("list[object]", obj)


def _finite(obj: object) -> float | None:
    """`obj` as a float, or None when it is not a finite number. JSON may hold an integer of
    any size, and one too large for a float raises OverflowError, not ValueError: it is
    refused here like any other bad value."""
    if isinstance(obj, bool) or not isinstance(obj, (int, float)):
        return None
    try:
        value = float(obj)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _side(obj: object, what: str) -> int:
    value = _finite(obj)
    if value is None or not 1 <= int(value) <= MAX_IMAGE_SIDE:
        raise _bad(what)
    return int(value)


def _text(obj: object, what: str) -> str:
    if obj is None:
        return ""
    if not isinstance(obj, str) or len(obj) > MAX_REGION_CHARS:
        raise _bad(what)
    return obj


def _numbers(obj: object, count: int) -> list[float] | None:
    """`count` finite numbers from a list, or None when it is anything else."""
    if not isinstance(obj, (list, tuple)):
        return None
    row = cast("Sequence[object]", obj)
    if len(row) != count:
        return None
    out: list[float] = []
    for item in row:
        value = _finite(item)
        if value is None:
            return None
        out.append(value)
    return out


def _in_reach(values: Sequence[float] | None) -> bool:
    """Whether there are coordinates and none is further out than any page is wide."""
    return values is not None and all(abs(value) <= MAX_IMAGE_SIDE for value in values)


def _bbox(obj: object) -> tuple[float, float, float, float] | None:
    """A pixel box, ordered, or None: a reader's bad box loses the highlight, not the text.
    A coordinate further out than any page is wide is a bad box too, so the arithmetic on
    boxes (`group_lines`) never meets a number it could overflow on."""
    values = _numbers(obj, 4)
    if values is None or not _in_reach(values):
        return None
    x0, x1 = sorted((values[0], values[2]))
    y0, y1 = sorted((values[1], values[3]))
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _poly_bbox(obj: object) -> tuple[float, float, float, float] | None:
    if not isinstance(obj, (list, tuple)):
        return None
    points = [_numbers(point, 2) for point in cast("Sequence[object]", obj)]
    if len(points) < 3 or any(point is None for point in points):
        return None
    xs = [point[0] for point in points if point is not None]
    ys = [point[1] for point in points if point is not None]
    return _bbox([min(xs), min(ys), max(xs), max(ys)])


def _score(obj: object) -> float | None:
    value = _finite(obj)
    return None if value is None else min(max(value, 0.0), 1.0)


def _label(obj: object) -> str:
    """The reader's label as a slug when it is one this module knows, else ``text``: a label
    is the reader's own string, and one made of a consumer number must not be kept."""
    if not isinstance(obj, str):
        raise _bad("label")
    slug = _LABEL.sub("_", obj[:64].lower()).strip("_")
    return slug if slug in _KINDS or slug in _TEXT_LABELS else "text"


def _check_total(regions: Sequence[OcrRegion]) -> None:
    if sum(len(region.content) for region in regions) > MAX_PAGE_CHARS:
        raise _bad("page size")


def check_page(page: OcrPage) -> None:
    """Refuse a page whose fields are not what `OcrPage` promises. The parsers here build one
    that is; an OCR port may build its own, the dataclasses check no field of a region, and a
    wrong type or a number too large to divide would surface as a TypeError or OverflowError
    in whatever touched it first. Raises `OcrReplyError`."""
    # Read as plain objects: the declared types are the very thing being checked.
    number, *sides = cast("tuple[object, ...]", (page.page, page.width, page.height))
    if not isinstance(number, int) or not 1 <= number <= INT4_MAX:
        raise _bad("page number")
    if not all(isinstance(side, int) and 1 <= side <= MAX_IMAGE_SIDE for side in sides):
        raise _bad("page size")
    for region in cast("Sequence[object]", page.regions):
        if not isinstance(region, OcrRegion):
            raise _bad("region")
        label, content, bbox, confidence = cast(
            "tuple[object, ...]", (region.label, region.content, region.bbox, region.confidence)
        )
        if not isinstance(label, str) or not isinstance(content, str):
            raise _bad("region")
        if bbox is not None and not _in_reach(_numbers(bbox, 4)):
            raise _bad("region box")
        if confidence is not None and _score(confidence) != confidence:
            raise _bad("region score")
    _check_total(page.regions)


def _unsure_share(certainty: object) -> float | None:
    """The share of tokens the model doubted, from the OCR service's two counts. A count that
    makes no sense is no count: it only feeds a report, so it is no reason to lose the page."""
    if not isinstance(certainty, dict):
        return None
    counts = cast("dict[str, object]", certainty)
    tokens, unsure = counts.get("tokens"), counts.get("unsure")
    if not isinstance(tokens, int) or not isinstance(unsure, int) or not 0 <= unsure <= tokens:
        return None
    return unsure / tokens if tokens else None


def parse_paddleocr_vl(result: object, *, page: int, engine: str = "paddleocr-vl") -> OcrPage:
    """One page of a PaddleOCR-VL result (`*_res.json`) as an `OcrPage`.

    `parsing_res_list` is already in reading order. Keys this function does not use are
    ignored, so a model release that adds one does not stop ingestion; the keys it does use
    are checked exactly.
    """
    root = _mapping(result, "result")
    width, height = _side(root.get("width"), "width"), _side(root.get("height"), "height")
    regions: list[OcrRegion] = []
    for item in _list(root.get("parsing_res_list"), "region list"):
        raw = _mapping(item, "region")
        content = _text(raw.get("block_content"), "content")
        if not content.strip():
            continue  # a picture, a seal, a rule: a region with nothing to read
        regions.append(
            OcrRegion(
                label=_label(raw.get("block_label")),
                content=content,
                bbox=_bbox(raw.get("block_bbox")),
            )
        )
    _check_total(regions)
    return OcrPage(
        page=page,
        width=width,
        height=height,
        regions=tuple(regions),
        engine=engine,
        unsure=_unsure_share(root.get("certainty")),
    )


def parse_paddleocr_lines(
    result: object, *, page: int, width: int, height: int, engine: str = "pp-ocrv5"
) -> OcrPage:
    """One page of a PaddleOCR line-OCR result (`rec_texts`, `rec_scores`, `rec_boxes` or
    `rec_polys`) as an `OcrPage` of ``line`` regions, in the reader's own order.

    `width` and `height` are the picture's, used when the reply gives no size of its own. The
    OCR service does: it turns a phone photo upright first, and the boxes are on that picture.
    """
    root = _mapping(result, "result")
    texts = _list(root.get("rec_texts"), "line list")
    scores = root.get("rec_scores")
    boxes = root.get("rec_boxes")
    polys = root.get("rec_polys")
    score_list = cast("Sequence[object]", scores) if isinstance(scores, (list, tuple)) else ()
    box_list = cast("Sequence[object]", boxes) if isinstance(boxes, (list, tuple)) else ()
    poly_list = cast("Sequence[object]", polys) if isinstance(polys, (list, tuple)) else ()
    regions: list[OcrRegion] = []
    for index, item in enumerate(texts):
        content = _text(item, "line")
        if not content.strip():
            continue
        bbox = _bbox(box_list[index]) if index < len(box_list) else None
        if bbox is None and index < len(poly_list):
            bbox = _poly_bbox(poly_list[index])
        regions.append(
            OcrRegion(
                label=LINE_LABEL,
                content=content,
                bbox=bbox,
                confidence=_score(score_list[index]) if index < len(score_list) else None,
            )
        )
    _check_total(regions)
    return OcrPage(
        page=page,
        width=_side(root.get("width", width), "width"),
        height=_side(root.get("height", height), "height"),
        regions=tuple(regions),
        engine=engine,
    )


# ------------------------------------------------------------------------------ HTML table


_Cell = tuple[str, int, int, bool]  # text, colspan, rowspan, whether it is a header cell

# What a reply wraps a table in that is not on the page: a Markdown fence, a model's own token.
_WRAPPING: Final = re.compile(r"```[a-z]{0,16}|<\|[a-z_]{1,32}\|>", re.IGNORECASE)
# Tags that do not separate the text on either side of them. Any other tag in a cell does:
# `<div>4</div><div>5</div>` is two numbers, not 45.
_INLINE_TAGS: Final = frozenset(
    {"a", "b", "em", "font", "i", "mark", "s", "small", "span", "strong", "sub", "sup", "u"}
)


def _has_words(text: str) -> bool:
    return any(char.isalnum() for char in text)


class _TableReader(HTMLParser):
    """Collects the cells of the first table in a fragment. Tokenizes only: nothing is
    rendered, fetched or executed, and entities are decoded by the standard library.

    Reading stops at that table's closing tag: a second table after it is another table, and
    its rows appended to the first grid would sit under the first table's column headers.

    What the grid would lose or misplace is not dropped unseen: `unreadable` says there was a
    second table that no cell holds, words outside every cell (before the table, after it, a
    caption, between two rows), or a span that is not a plain count this reader can follow.
    A region like that is not a grid. `breaks` are the rows a row group starts or ends at,
    which is as far as the HTML table model lets a rowspan reach."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[_Cell]] = []
        self.breaks: set[int] = set()
        self._cell: list[str] | None = None
        self._spans = (1, 1)
        self._is_th = False
        self._in_head = False
        self._depth = 0
        self._done = False
        self.unreadable = False
        self.cells = 0
        self.overflow = False

    def _span(self, attrs: list[tuple[str, str | None]], name: str) -> int:
        """A span attribute as a count. One that is not plain digits from 1 to `MAX_SPAN` makes
        the table unreadable: guessed at, it puts later values under another column's header."""
        value = dict(attrs).get(name, "1") or ""
        digits = value.strip().lstrip("0")
        if digits.isascii() and digits.isdigit() and len(digits) <= 4 and int(digits) <= MAX_SPAN:
            return int(digits)
        self.unreadable = True
        return 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._done:
            self.unreadable = self.unreadable or tag == "table"
            return
        # A nested table's text stays in the cell that holds it, its cells apart: `1.95` and
        # `3.10` in two inner cells are not `1.953.10`.
        self._separate(tag)
        if tag == "table":
            # Inside a table and in no cell: the first was never closed, or its rows are cut.
            self.unreadable = self.unreadable or (self._depth > 0 and self._cell is None)
            self._depth += 1
        if self._depth != 1:
            return
        if tag in ("thead", "tbody", "tfoot"):
            self._close_cell()
            self._in_head = tag == "thead"
            self.breaks.add(len(self.rows))
        elif tag == "tr":
            self._close_cell()
            if len(self.rows) >= MAX_TABLE_ROWS:
                self.overflow = True
            else:
                self.rows.append([])
        elif tag in ("td", "th"):
            self._close_cell()
            if not self.rows:
                self.rows.append([])
            self._cell = []
            self._spans = (self._span(attrs, "colspan"), self._span(attrs, "rowspan"))
            self._is_th = tag == "th" or self._in_head

    def _separate(self, tag: str) -> None:
        if self._cell is not None and tag not in _INLINE_TAGS:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self._done:
            return
        self._separate(tag)
        if tag == "table":
            if self._depth == 1:
                self._close_cell()
                self._done = True
            self._depth = max(self._depth - 1, 0)
        elif self._depth == 1:
            if tag in ("td", "th", "tr"):
                self._close_cell()
            elif tag in ("thead", "tbody", "tfoot"):
                self._close_cell()
                self._in_head = False
                self.breaks.add(len(self.rows))

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)
        else:
            self.unreadable = self.unreadable or _has_words(data)

    def _close_cell(self) -> None:
        if self._cell is None:
            return
        text = " ".join("".join(self._cell).split())
        self._cell = None
        self.cells += 1
        if self.cells > MAX_TABLE_CELLS or self.overflow:
            self.overflow = True
            return
        self.rows[-1].append((text, self._spans[0], self._spans[1], self._is_th))


def _expand_row(
    cells: Sequence[_Cell], carried: dict[int, tuple[str, int]]
) -> tuple[list[str], bool] | None:
    """One row with its spans expanded, and whether it is a header row; None past the column
    cap or where two cells overlap. `carried` maps a column to the text a rowspan above still
    owes it, and for how many more rows; it is replaced with what this row leaves for the
    next one.

    A cell takes the first column no rowspan above holds, as in the HTML table model. One
    whose colspan then runs into a column that is held claims a slot twice: the model calls
    that an error and a browser draws the two on top of each other. No grid says what the
    reader meant there (whichever cell wins, a later value lands under another column's
    header), so the table is refused."""
    line: list[str] = []
    is_header = bool(cells) and all(cell[3] for cell in cells)
    owed: dict[int, tuple[str, int]] = {}  # by this row's own spans, to the rows below
    reach = max(carried, default=-1)  # the last column a row above still owes
    taken = 0
    while taken < len(cells) or len(line) <= reach:
        column = len(line)
        if column >= MAX_TABLE_COLUMNS:
            return None
        above = carried.get(column)
        if above is not None:
            line.append(above[0])
            continue
        if taken == len(cells):
            line.append("")
            continue
        text, colspan, rowspan, _ = cells[taken]
        taken += 1
        for offset in range(min(colspan, MAX_TABLE_COLUMNS - column)):
            if column + offset in carried:
                return None
            line.append(text)
            if rowspan > 1:
                owed[column + offset] = (text, rowspan - 1)
    for column, (text, left) in carried.items():
        if left > 1:
            owed[column] = (text, left - 1)
    carried.clear()
    carried.update(owed)
    return line, is_header


def _table_rows(html: str) -> tuple[list[list[_Cell]], set[int]] | None:
    """The rows of the table in `html` as the reader wrote them, spans not yet expanded, and
    where its row groups begin and end; None when the markup cannot be tokenized, holds more
    rows or cells than the caps, or is not one readable table (`_TableReader`)."""
    reader = _TableReader()
    try:
        reader.feed(_WRAPPING.sub(" ", html))
        reader.close()
    except (ValueError, AssertionError):  # the tokenizer's own refusals of malformed markup
        return None
    return None if reader.overflow or reader.unreadable else (reader.rows, reader.breaks)


@dataclass(slots=True)
class _Grid:
    """A table with its spans expanded, before the short rows are padded."""

    lines: list[list[str]] = field(default_factory=list[list[str]])
    head: int = 0
    """How many rows the leading run of all-`th` rows has."""
    bare: set[int] = field(default_factory=set[int])
    """Rows with no cell of their own, only what rowspans above carry down."""
    merged_header: bool = False
    size: int = 0
    """Characters and cells expanded so far (`MAX_TABLE_CHARS`)."""

    def expand(self, source: list[list[_Cell]], breaks: set[int], limit: int) -> bool:
        """Take in the rows of a table. False when they are not one grid or are past `limit`."""
        carried: dict[int, tuple[str, int]] = {}
        cells_so_far = 0
        # Every row is expanded, an empty `<tr>` too: a rowspan above still counts it as a row.
        for index, cells in enumerate(source):
            if carried and index in breaks:
                return False  # a rowspan that runs out of its row group
            expanded = _expand_row(cells, carried)
            if expanded is None:
                return False
            line, is_header = expanded
            cells_so_far += len(line)
            self.size += len(line) + sum(map(len, line))
            if cells_so_far > MAX_TABLE_CELLS or self.size > limit:
                return False
            if line:  # else no cell of its own and none owed from above: not a row at all
                self._append(line, cells, is_header=is_header)
        return bool(self.lines)

    def _append(self, line: list[str], cells: Sequence[_Cell], *, is_header: bool) -> None:
        at = len(self.lines)
        if at == 0:
            self.merged_header = any(colspan > 1 for _, colspan, _, _ in cells)
        if not cells:
            if at and self.head == at:
                return  # it only repeats the header above it (see `_read_table`)
            self.bare.add(at)
        if is_header and self.head == at:
            self.head = at + 1
        self.lines.append(line)


def _read_table(html: str, budget: int) -> tuple[DocTable | None, int]:
    """The table in `html`, and the size of its expanded grid (`MAX_TABLE_CHARS`). The table
    is None when it cannot be read as one grid (`parse_html_table`) or is beyond `budget`; the
    size is then what was expanded before giving up, so a caller sharing a budget still
    counts the work.

    A row with no cell of its own under a header row (a `th rowspan=2` over an empty `<tr>`)
    is more of that header and is left out: read as a body row it would index the header as
    data, `Slab: Slab | Rate: Rate`. It holds nothing the row above it does not."""
    source = _table_rows(html)
    if source is None:
        return None, 0
    # A span costs the reply nothing, so the grid is held to a multiple of what was sent too.
    limit = min(budget, MAX_TABLE_CHARS, _GRID_FLOOR + _GRID_RATIO * len(html))
    grid = _Grid()
    if not grid.expand(*source, limit):
        return None, grid.size
    width = max(map(len, grid.lines))
    # Short rows are padded, and the padding is cells too.
    size = grid.size + sum(width - len(line) for line in grid.lines)
    if len(grid.lines) * width > MAX_TABLE_CELLS or size > limit:
        return None, size
    rows = tuple(tuple(line + [""] * (width - len(line))) for line in grid.lines)
    header_rows = grid.head or subheader_rows(rows, grid.merged_header)
    body = header_rows
    while body in grid.bare:  # the same under a header that no `th` marked
        body += 1
    rows = rows[:header_rows] + rows[body:]
    if header_rows >= len(rows):
        # No row is left to be a body (one row, every row `th`, an unclosed `<thead>`), and a
        # header with no body renders nothing: no header, so every row is rendered.
        header_rows = 0
    # A longer run of `th` rows is not a header: every header row is repeated on every body
    # row, so the rows past the cap are rendered as body rows instead.
    return DocTable(rows=rows, header_rows=min(header_rows, MAX_HEADER_ROWS)), size


def parse_html_table(html: str) -> DocTable | None:
    """The table in `html` as a grid with spans expanded, or None when there is none, it is
    beyond the caps, its cells overlap, or more than the one table is there. A spanned cell's
    text is repeated in every cell it covers, so each value still sits under its own column
    header."""
    return _read_table(html, MAX_TABLE_CHARS)[0]


def strip_tags(html: str) -> str:
    """A table fragment's text with the markup removed: what is kept when the grid cannot be."""
    return " ".join(_TAG.sub(" ", html).split())


# ------------------------------------------------------------------------- lines to blocks


def group_lines(page: OcrPage) -> tuple[OcrRegion, ...]:
    """Line regions in reading order, joined into paragraph regions.

    Lines are read top to bottom, and left to right within a row of the page. Consecutive
    lines closer than most of a line's height are one paragraph, joined with newlines so the
    structure stage still sees where each line began. Lines without a box keep the reader's
    order and follow the placed ones. A page with two columns is read across, not down: line
    OCR has no layout, which is why the vision model is the route for such a page.
    """
    check_page(page)
    placed = [r for r in page.regions if r.bbox is not None]
    loose = [r for r in page.regions if r.bbox is None]
    if not placed:
        return tuple(page.regions)

    def box(region: OcrRegion) -> tuple[float, float, float, float]:
        assert region.bbox is not None  # noqa: S101 - `placed` holds only boxed regions
        return region.bbox

    line_height = statistics.median(box(r)[3] - box(r)[1] for r in placed)
    placed.sort(key=lambda r: ((box(r)[1] + box(r)[3]) / 2, box(r)[0]))
    rows: list[list[OcrRegion]] = []
    for region in placed:
        centre = (box(region)[1] + box(region)[3]) / 2
        if rows and abs(centre - _row_centre(rows[-1])) <= 0.5 * line_height:
            rows[-1].append(region)
        else:
            rows.append([region])
    paragraphs: list[list[list[OcrRegion]]] = []
    for row in rows:
        row.sort(key=lambda r: box(r)[0])
        top = min(box(r)[1] for r in row)
        if paragraphs:
            previous_bottom = max(box(r)[3] for r in paragraphs[-1][-1])
            if top - previous_bottom <= 0.8 * line_height:
                paragraphs[-1].append(row)
                continue
        paragraphs.append([row])
    out = [_join_rows(paragraph) for paragraph in paragraphs]
    out.extend(loose)
    return tuple(out)


def _row_centre(row: Sequence[OcrRegion]) -> float:
    first = row[0].bbox
    return 0.0 if first is None else (first[1] + first[3]) / 2


def _join_rows(rows: Sequence[Sequence[OcrRegion]]) -> OcrRegion:
    regions = [region for row in rows for region in row]
    boxes = [region.bbox for region in regions if region.bbox is not None]
    weights = [(len(r.content), r.confidence) for r in regions if r.confidence is not None]
    total = sum(weight for weight, _ in weights)
    confidence = (
        sum(weight * score for weight, score in weights) / total if total and weights else None
    )
    return OcrRegion(
        label="text",
        content="\n".join(" ".join(r.content.strip() for r in row) for row in rows),
        bbox=(
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        ),
        confidence=confidence,
    )


def _fraction(
    bbox: tuple[float, float, float, float] | None, width: int, height: int
) -> tuple[float, float, float, float] | None:
    if bbox is None:
        return None
    x0, x1 = (min(max(v / width, 0.0), 1.0) for v in (bbox[0], bbox[2]))
    y0, y1 = (min(max(v / height, 0.0), 1.0) for v in (bbox[1], bbox[3]))
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def docir_blocks(page: OcrPage, route: PageRoute, *, start_order: int = 0) -> tuple[DocBlock, ...]:
    """An OCR page as DocIR blocks in reading order, boxes as fractions of the page.

    Line regions are grouped into paragraphs first; the vision model's lose what is a signature
    or a logo and not writing (`ocr_marks`). A table's HTML becomes its grid; one that
    cannot be read as a grid keeps its text as a table block with no cells, which the quality
    gate then refuses (`table_shape`) so the page escalates instead of indexing a table whose
    columns are lost. The page's tables are expanded within one budget (`MAX_TABLE_CHARS`
    and `MAX_TABLE_ROWS`); a table past it is one of those that cannot be read as a grid.
    """
    check_page(page)
    regions = (
        group_lines(page)
        if any(r.label == LINE_LABEL for r in page.regions)
        else drop_marks(page.regions)
    )
    blocks: list[DocBlock] = []
    left = MAX_TABLE_CHARS  # one budget for the page's tables: a reply may hold thousands
    rows_left = MAX_TABLE_ROWS
    for region in regions:
        kind = _KINDS.get(region.label, DocKind.PARAGRAPH)
        table: DocTable | None = None
        if kind is DocKind.TABLE and left > 0:  # with nothing left, no grid: `table_shape`
            table, used = _read_table(region.content, left)
            left = max(left - used, 0)
            rows_left -= len(table.rows) if table is not None else 0
            if rows_left < 0:
                table, left = None, 0
        text = strip_tags(region.content) if kind is DocKind.TABLE else region.content.strip()
        if not text and table is not None:  # cells such as `<1>`, which look like tags
            text = " ".join(cell for row in table.rows for cell in row if cell)
        if not text:
            continue
        order = start_order + len(blocks)
        blocks.append(
            DocBlock(
                id=f"p{page.page}-{route.value}-{order}",
                page=page.page,
                order=order,
                kind=kind,
                text=text,
                bbox=_fraction(region.bbox, page.width, page.height),
                confidence=region.confidence,
                source_extractor=route.value,
                table=table,
            )
        )
    return tuple(blocks)
