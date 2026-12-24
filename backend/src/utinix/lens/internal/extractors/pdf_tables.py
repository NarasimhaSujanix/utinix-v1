"""Ruled tables on a PDF page: the grid its rules draw, and the text-layer characters in each cell.

A text PDF draws a table as rules (stroked lines, or thin filled rectangles) and places the text
between them. The text layer alone gives flat lines, so a value loses the header it sits under.
This module reads the rules through PDFium, finds the closed grids they form ("lattice" tables)
and puts every character that lies in a grid into exactly one cell. The cells are rendered
through the same row renderer every other reader uses (`docir.blocks_from_docir`, `rows`), one
TABLE block per body row as `Header: value | Header: value`, each with the box of its row.

Only a ruled grid counts. Columns that are merely aligned are not looked for: on real documents
that signal is wrong far more often than right.

The rule everywhere is "never lose or change text, and when in doubt read the page flat":

- a character is assigned by the centre of its box, and must lie inside its cell: one that
  crosses a rule, sits in a cell that is not closed, or touches the grid from outside makes
  the whole table doubtful;
- a word is never cut: where two neighbouring characters of a line fall in different cells
  with no white space between them, the table is doubtful;
- a table whose header would not survive the row renderer (a header over a column with no
  value, two different header cells with the same text in one column) is doubtful;
- a doubtful table is dropped and its text stays in the page's flat lines, exactly as it was.

Merged cells are supported: a missing interior rule joins the cells on both sides, and the
merged cell's text is repeated in every row and column it covers, as the Word, OCR and Docling
readers already do, so each value still sits under its own header.

One row may lie outside the closed grid: a header row set between two level rules with no rule
between its cells. A rule as long as the grid, just past the side the page shows on top, with
nothing ruled between, offers such a band. It is taken as the header row only when its text
sits as cells there: in two columns or more, inside the grid's column lines, with a clear gap
at each. Otherwise the band's text stays flat and the grid alone is the table.

Payloads are untrusted. The path objects, segments, rules, cells and tables looked at on a page
are all bounded; over a bound the page has no tables. Nothing here recurses, and a coordinate
that is not finite gives no table. Nothing here logs, and no error carries text (I-1).
"""

# pypdfium2 ships no usable type information, so pyright strict cannot see through its API.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

import ctypes
import math
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import Final

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from utinix.lens.internal.boxes import pdf_box
from utinix.lens.internal.docir import DocBlock, DocKind, DocTable, blocks_from_docir
from utinix.lens.internal.extractors.rows import (
    clean_key,
    key_value_rows,
    render_row,
    stack_headers,
    subheader_rows,
)
from utinix.lens.internal.failures import IngestionError
from utinix.lens.internal.model import Block, BlockKind

Rect = tuple[float, float, float, float]  # left, bottom, right, top in page space
Rule = tuple[float, float, float]  # the fixed coordinate, then where the rule starts and ends
Mark = tuple[int, Rect]  # a character's offset in its line, and its box
MarkedLine = tuple[str, Sequence[Mark]]  # a text line and the boxes of its characters
Line = tuple[str, Rect | None]  # a line of text and its rect, as the flat reader has it

# Hard bounds on hostile input. Over any of them the page has no tables.
MAX_OBJECTS: Final = 100_000  # page objects of any kind walked on a page, forms opened
MAX_PATHS: Final = 20_000  # path objects looked at on a page
MAX_SEGMENTS: Final = 100_000  # path segments read on a page
MAX_PATH_SEGMENTS: Final = 8_000  # one path with more is an outline drawing: it is not read
MAX_RULE_PIECES: Final = 20_000  # straight axis-aligned pieces kept before they are joined
MAX_RULES: Final = 1_200  # joined rules on a page
MAX_TABLES: Final = 32  # grids on a page
MAX_CELLS: Final = 10_000  # cells in one grid
MAX_SIDE: Final = 512  # rows or columns in one grid
MAX_CELL_LINES: Final = 40  # text lines in one cell: more is a page frame, not a table cell

_MAX_FORM_DEPTH: Final = 15  # Form XObjects opened inside one another, as pypdfium2 has it
_SNAP: Final = 1.5  # points: rules this close across are one rule (a double line, a thick line)
_JOIN: Final = 1.5  # points: pieces of a rule this close end to end are one piece
_TOUCH: Final = 1.5  # points: a rule ending this close to another meets it
_THIN: Final = 3.0  # points: a filled shape no thicker than this is a rule
_MIN_PIECE: Final = 2.0  # points: shorter straight pieces are not rules
_MIN_RULE: Final = 8.0  # points: a joined rule shorter than this is not a table rule
_SLOPE: Final = 0.1  # rise over run a rule may have and still count as level
_EDGE_SLACK: Final = 3.0  # points a rule may fall short of a cell's side and still close it
_STRADDLE: Final = 1.5  # points a character's box may reach past its cell
_MIN_CLOSED: Final = 0.8  # share of a grid's area that its closed cells must cover
_OUTSIDE: Final = -1

# What may go wrong inside the finder: PDFium refusing a call, a number that cannot be
# computed, a shape the code did not expect, the renderer's output allowance. Any of them means
# the page is read flat; none of them may fail the document.
FINDER_ERRORS: Final = (
    pdfium.PdfiumError,
    ctypes.ArgumentError,
    ArithmeticError,
    LookupError,
    ValueError,
    TypeError,
    AttributeError,
    IngestionError,
)


class _OverCapError(ValueError):
    """A bound on hostile input was passed: the page has no tables. Carries nothing."""


# ------------------------------------------------------------------------------ the rules


class _Pieces:
    """Straight axis-aligned pieces of the paths on a page, level and upright apart."""

    __slots__ = ("finite", "level", "upright")

    def __init__(self) -> None:
        self.level: list[Rule] = []
        self.upright: list[Rule] = []
        self.finite = True

    def edge(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """One stroked straight segment."""
        if not (
            math.isfinite(x0) and math.isfinite(y0) and math.isfinite(x1) and math.isfinite(y1)
        ):
            self.finite = False
            return
        run, rise = abs(x1 - x0), abs(y1 - y0)
        if run >= _MIN_PIECE and rise <= min(_SNAP, _SLOPE * run):
            self.level.append(((y0 + y1) / 2, min(x0, x1), max(x0, x1)))
        elif rise >= _MIN_PIECE and run <= min(_SNAP, _SLOPE * rise):
            self.upright.append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))

    def bar(self, left: float, bottom: float, right: float, top: float) -> None:
        """The bounds of one filled shape: a rule when it is thin."""
        if not (
            math.isfinite(left)
            and math.isfinite(bottom)
            and math.isfinite(right)
            and math.isfinite(top)
        ):
            self.finite = False
            return
        width, height = right - left, top - bottom
        if height <= _THIN and width >= _MIN_PIECE and width >= 2 * height:
            self.level.append(((bottom + top) / 2, left, right))
        elif width <= _THIN and height >= _MIN_PIECE and height >= 2 * width:
            self.upright.append(((left + right) / 2, bottom, top))


_Matrix = tuple[float, float, float, float, float, float]
_IDENTITY: Final[_Matrix] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _placed(obj: object, outer: _Matrix) -> _Matrix:
    """The matrix that takes an object's own points to page space: its own matrix, then
    `outer`, the placement of every Form XObject it is nested in (PDFium reports a nested
    object in its form's space, see `pdf_facts._page_bounds`)."""
    own = pdfium_raw.FS_MATRIX()
    if not pdfium_raw.FPDFPageObj_GetMatrix(obj, own):
        raise ValueError("pdf object has no matrix")
    a, b, c, d, e, f = own.a, own.b, own.c, own.d, own.e, own.f
    a2, b2, c2, d2, e2, f2 = outer
    return (
        a * a2 + b * c2,
        a * b2 + b * d2,
        c * a2 + d * c2,
        c * b2 + d * d2,
        e * a2 + f * c2 + e2,
        e * b2 + f * d2 + f2,
    )


def _read_stroked(path: object, count: int, matrix: _Matrix, pieces: _Pieces) -> None:
    """The straight segments of one stroked path, with the line that closes each shape."""
    a, b, c, d, e, f = matrix
    x_ref, y_ref = ctypes.c_float(), ctypes.c_float()
    start: tuple[float, float] | None = None  # where the open shape began
    last: tuple[float, float] | None = None
    for index in range(count):
        segment = pdfium_raw.FPDFPath_GetPathSegment(path, index)
        if not segment or not pdfium_raw.FPDFPathSegment_GetPoint(segment, x_ref, y_ref):
            raise ValueError("pdf path segment could not be read")
        x = a * x_ref.value + c * y_ref.value + e
        y = b * x_ref.value + d * y_ref.value + f
        kind = pdfium_raw.FPDFPathSegment_GetType(segment)
        if kind == pdfium_raw.FPDF_SEGMENT_MOVETO or start is None or last is None:
            start = last = (x, y)
        else:
            if kind == pdfium_raw.FPDF_SEGMENT_LINETO:
                pieces.edge(last[0], last[1], x, y)
            last = (x, y)
        if pdfium_raw.FPDFPathSegment_GetClose(segment):
            pieces.edge(last[0], last[1], start[0], start[1])
            last = start


def _read_filled(path: object, count: int, matrix: _Matrix, pieces: _Pieces) -> None:
    """The bounds of each shape of a path that is only filled, when the shape is straight and
    thin. A shape with a curve, or one already thicker than a rule both ways, cannot be a
    rule: the rest of it is passed over without reading its points, which is most of what
    outline drawings (logos, text drawn as shapes) cost."""
    a, b, c, d, e, f = matrix
    x_ref, y_ref = ctypes.c_float(), ctypes.c_float()
    bounds = [0.0, 0.0, 0.0, 0.0]
    live = dead = False  # a shape is open and may be a rule; or it cannot be one
    for index in range(count):
        segment = pdfium_raw.FPDFPath_GetPathSegment(path, index)
        if not segment:
            raise ValueError("pdf path segment could not be read")
        kind = pdfium_raw.FPDFPathSegment_GetType(segment)
        moved = kind == pdfium_raw.FPDF_SEGMENT_MOVETO
        if dead and not moved:
            continue
        if not moved and kind != pdfium_raw.FPDF_SEGMENT_LINETO:
            live, dead = False, True
            continue
        if not pdfium_raw.FPDFPathSegment_GetPoint(segment, x_ref, y_ref):
            raise ValueError("pdf path segment could not be read")
        x = a * x_ref.value + c * y_ref.value + e
        y = b * x_ref.value + d * y_ref.value + f
        if moved or not live:
            if live:
                pieces.bar(bounds[0], bounds[1], bounds[2], bounds[3])
            bounds = [x, y, x, y]
            live, dead = True, False
        else:
            bounds[0], bounds[1] = min(bounds[0], x), min(bounds[1], y)
            bounds[2], bounds[3] = max(bounds[2], x), max(bounds[3], y)
            if bounds[2] - bounds[0] > _THIN and bounds[3] - bounds[1] > _THIN:
                live, dead = False, True
                continue
        if pdfium_raw.FPDFPathSegment_GetClose(segment):
            pieces.bar(bounds[0], bounds[1], bounds[2], bounds[3])
            live = False
    if live:
        pieces.bar(bounds[0], bounds[1], bounds[2], bounds[3])


class _PathReader:
    """Reads the paths of one page into straight pieces, within the page's bounds."""

    __slots__ = ("_fill", "_stroke", "paths", "pieces", "segments")

    def __init__(self) -> None:
        self.pieces = _Pieces()
        self.paths = self.segments = 0
        self._fill, self._stroke = ctypes.c_int(), ctypes.c_int()

    def read(self, path: object, outer: _Matrix) -> bool:
        """Add one path's pieces. False when the page is over a bound."""
        self.paths += 1
        if self.paths > MAX_PATHS:
            return False
        count = pdfium_raw.FPDFPath_CountSegments(path)
        if count <= 0 or count > MAX_PATH_SEGMENTS:
            return True
        if not pdfium_raw.FPDFPath_GetDrawMode(path, self._fill, self._stroke):
            return True
        stroked = bool(self._stroke.value)
        if not stroked and self._fill.value == pdfium_raw.FPDF_FILLMODE_NONE:
            return True  # not painted: a clip
        self.segments += count
        if self.segments > MAX_SEGMENTS:
            return False
        matrix = _placed(path, outer)
        if stroked:
            _read_stroked(path, count, matrix, self.pieces)
        else:
            _read_filled(path, count, matrix, self.pieces)
        return len(self.pieces.level) + len(self.pieces.upright) <= MAX_RULE_PIECES


def page_rules(page: pdfium.PdfPage) -> tuple[list[Rule], list[Rule]] | None:
    """The straight level and upright pieces drawn on a page, in page space, or None when the
    page is over a bound or holds a coordinate that is not finite.

    The page's objects are walked through PDFium's own calls, Form XObjects included, with a
    list of forms still to open in place of a recursion: the depth is the file's, and so is
    the number of objects, and both are bounded here.
    """
    reader = _PathReader()
    objects = 0
    # Each entry: what holds the objects, whether it is a form, its placement, its depth.
    pending: list[tuple[object, bool, _Matrix, int]] = [(page.raw, False, _IDENTITY, 0)]
    while pending:
        holder, nested, outer, depth = pending.pop()
        count = (
            pdfium_raw.FPDFFormObj_CountObjects(holder)
            if nested
            else pdfium_raw.FPDFPage_CountObjects(holder)
        )
        objects += max(count, 0)
        if objects > MAX_OBJECTS:
            return None
        for index in range(count):
            obj = (
                pdfium_raw.FPDFFormObj_GetObject(holder, index)
                if nested
                else pdfium_raw.FPDFPage_GetObject(holder, index)
            )
            if not obj:
                raise ValueError("pdf object could not be read")
            kind = pdfium_raw.FPDFPageObj_GetType(obj)
            if kind == pdfium_raw.FPDF_PAGEOBJ_PATH:
                if not reader.read(obj, outer):
                    return None
            elif kind == pdfium_raw.FPDF_PAGEOBJ_FORM and depth < _MAX_FORM_DEPTH:
                pending.append((obj, True, _placed(obj, outer), depth + 1))
    pieces = reader.pieces
    return (pieces.level, pieces.upright) if pieces.finite else None


# ------------------------------------------------------------------------------- the grid


_Bands = tuple[float | None, float | None, float | None, float | None]
_NO_BANDS: Final[_Bands] = (None, None, None, None)
_HEADER_SIDE: Final = {0: 3, 90: 0, 180: 1, 270: 2}  # the side a page's rotation puts on top


@dataclass(frozen=True, slots=True)
class Grid:
    """One closed ruled grid in page space.

    `xs` and `ys` are the rule positions, ascending. `region[iy][ix]` names the cell that the
    box between `xs[ix]`, `xs[ix + 1]`, `ys[iy]` and `ys[iy + 1]` belongs to, or -1 when that
    box is not part of a closed rectangular cell. `spans[region]` is the cell's range of boxes,
    (ix0, iy0, ix1, iy1) with the ends exclusive: a merged cell covers more than one box.

    `bands` names, for the left, bottom, right and top side, where a rule as long as the grid
    lies past that side with nothing ruled between the two: a band that may hold the header
    row of the table, set without rules between its cells. None where there is no such rule.
    """

    xs: tuple[float, ...]
    ys: tuple[float, ...]
    region: tuple[tuple[int, ...], ...]
    spans: tuple[tuple[int, int, int, int], ...]
    bands: _Bands = (None, None, None, None)

    @property
    def bbox(self) -> Rect:
        return (self.xs[0], self.ys[0], self.xs[-1], self.ys[-1])


def _join(pieces: Sequence[Rule]) -> list[Rule]:
    """Pieces that lie on one line as one rule: positions within `_SNAP` of the first are the
    same line, and pieces that overlap or nearly touch are one piece. Short rules are dropped
    after the joining, so a rule drawn cell by cell still counts whole."""
    ordered = sorted(pieces)
    rules: list[Rule] = []
    at = 0
    while at < len(ordered):
        end = at
        while end < len(ordered) and ordered[end][0] - ordered[at][0] <= _SNAP:
            end += 1
        position = (ordered[at][0] + ordered[end - 1][0]) / 2
        spans = sorted((start, stop) for _, start, stop in ordered[at:end])
        start, stop = spans[0]
        for next_start, next_stop in spans[1:]:
            if next_start <= stop + _JOIN:
                stop = max(stop, next_stop)
                continue
            rules.append((position, start, stop))
            start, stop = next_start, next_stop
        rules.append((position, start, stop))
        at = end
    return [rule for rule in rules if rule[2] - rule[1] >= _MIN_RULE]


def _find(parent: list[int], node: int) -> int:
    while parent[node] != node:
        parent[node] = parent[parent[node]]
        node = parent[node]
    return node


def _connected(level: Sequence[Rule], upright: Sequence[Rule]) -> list[tuple[list[int], list[int]]]:
    """Rules that meet, as groups: the level and the upright rules of each group."""
    parent = list(range(len(level) + len(upright)))
    by_x = sorted(range(len(upright)), key=lambda index: upright[index][0])
    positions = [upright[index][0] for index in by_x]
    for h_index, (y, x0, x1) in enumerate(level):
        low = bisect_left(positions, x0 - _TOUCH)
        high = bisect_right(positions, x1 + _TOUCH)
        for slot in range(low, high):
            v_index = by_x[slot]
            _, y0, y1 = upright[v_index]
            if y0 - _TOUCH <= y <= y1 + _TOUCH:
                parent[_find(parent, h_index)] = _find(parent, len(level) + v_index)
    groups: dict[int, tuple[list[int], list[int]]] = {}
    for h_index in range(len(level)):
        groups.setdefault(_find(parent, h_index), ([], []))[0].append(h_index)
    for v_index in range(len(upright)):
        groups.setdefault(_find(parent, len(level) + v_index), ([], []))[1].append(v_index)
    return list(groups.values())


class _Coverage:
    """How much of a stretch along one line is ruled: the rules on each line, sorted."""

    __slots__ = ("_ends", "_starts")

    def __init__(self, rules: Sequence[Rule]) -> None:
        self._starts: dict[float, list[float]] = {}
        self._ends: dict[float, list[float]] = {}
        for position, start, stop in sorted(rules):
            self._starts.setdefault(position, []).append(start)
            self._ends.setdefault(position, []).append(stop)

    def state(self, position: float, low: float, high: float) -> bool | None:
        """True when the stretch is ruled, False when it is open, None when it is neither."""
        starts, ends = self._starts.get(position, []), self._ends.get(position, [])
        covered = 0.0
        for index in range(bisect_right(ends, low), len(starts)):
            if starts[index] >= high:
                break
            covered += min(high, ends[index]) - max(low, starts[index])
        length = high - low
        if length <= 2 * _EDGE_SLACK:  # a sliver between a double rule: no room for doubt
            return covered * 2 >= length
        if length - covered <= _EDGE_SLACK:
            return True
        return False if covered <= _EDGE_SLACK else None


def _positions(rules: Sequence[Rule], crossing: Sequence[Rule]) -> list[float]:
    """Where the grid's lines lie along one axis: every rule's position, and the ends of the
    crossing rules where they run on past the outermost rule (a table drawn with no rule down
    its sides still ends where its level rules end)."""
    positions = sorted({rule[0] for rule in rules})
    if not positions or not crossing:
        return positions
    low, high = min(rule[1] for rule in crossing), max(rule[2] for rule in crossing)
    if low < positions[0] - _EDGE_SLACK:
        positions.insert(0, low)
    if high > positions[-1] + _EDGE_SLACK:
        positions.append(high)
    return positions


def _sides(
    rules: Sequence[Rule], positions: Sequence[float], stretches: Sequence[float]
) -> list[list[bool]] | None:
    """Whether each side of the grid's boxes along one axis is ruled: for every position, one
    answer per stretch between two crossing positions. None when a side is neither ruled nor
    open."""
    coverage = _Coverage(rules)
    sides: list[list[bool]] = []
    for position in positions:
        row: list[bool] = []
        for index in range(len(stretches) - 1):
            ruled = coverage.state(position, stretches[index], stretches[index + 1])
            if ruled is None:
                return None
            row.append(ruled)
        sides.append(row)
    return sides


def _closed_runs(sides: Sequence[bool]) -> list[bool]:
    """For the boxes along one edge of the grid, whether each may count as closed on that edge.

    `sides` are the rules that cross the edge, one more than the boxes. They cut the edge into
    runs of boxes (one cell, or a cell merged along the edge). A run is closed when a rule
    ends it on both sides; only the first and the last run can lack one, where the grid's own
    corner is open."""
    closed = [True] * (len(sides) - 1)
    if not sides[0]:
        for index in range(len(closed)):
            closed[index] = False
            if sides[index + 1]:
                break
    if not sides[-1]:
        for index in reversed(range(len(closed))):
            closed[index] = False
            if sides[index]:
                break
    return closed


def _close_frame(across: list[list[bool]], down: list[list[bool]]) -> None:
    """Close the outer sides that have no rule of their own but lie between rules that reach
    the edge of the grid: the rows of a table whose sides are not drawn. Decided from the rules
    as drawn, before any side is closed, so two open sides never close each other."""
    left = _closed_runs([row[0] for row in across])
    right = _closed_runs([row[-1] for row in across])
    bottom = _closed_runs([column[0] for column in down])
    top = _closed_runs([column[-1] for column in down])
    for iy, (at_left, at_right) in enumerate(zip(left, right, strict=True)):
        down[0][iy] = down[0][iy] or at_left
        down[-1][iy] = down[-1][iy] or at_right
    for ix, (at_bottom, at_top) in enumerate(zip(bottom, top, strict=True)):
        across[0][ix] = across[0][ix] or at_bottom
        across[-1][ix] = across[-1][ix] or at_top


def _boxes_joined(across: Sequence[Sequence[bool]], down: Sequence[Sequence[bool]]) -> list[int]:
    """Union-find over a grid's boxes, row by row, with one more node for everything around
    the grid: two boxes with no side between them are joined, and so is a box with an open
    outer side and the outside."""
    rows, columns = len(down[0]), len(across[0])
    outside = columns * rows
    parent = list(range(outside + 1))
    for iy in range(rows + 1):  # the level side under box (iy, ix), over box (iy - 1, ix)
        for ix in range(columns):
            if not across[iy][ix]:
                under = outside if iy == 0 else (iy - 1) * columns + ix
                over = outside if iy == rows else iy * columns + ix
                parent[_find(parent, under)] = _find(parent, over)
    for ix in range(columns + 1):  # the upright side left of box (iy, ix)
        for iy in range(rows):
            if not down[ix][iy]:
                left = outside if ix == 0 else iy * columns + ix - 1
                right = outside if ix == columns else iy * columns + ix
                parent[_find(parent, left)] = _find(parent, right)
    return parent


def _regions(
    across: Sequence[Sequence[bool]], down: Sequence[Sequence[bool]]
) -> tuple[list[tuple[int, int, int, int]], list[list[int]]]:
    """The closed rectangular cells of a grid, and the cell each box belongs to (-1 for none).
    Boxes with no side between them are one cell; boxes joined to the outside are no cell."""
    rows, columns = len(down[0]), len(across[0])
    parent = _boxes_joined(across, down)
    outside = columns * rows
    open_root = _find(parent, outside)
    extents: dict[int, list[int]] = {}  # root -> ix0, iy0, ix1, iy1, boxes
    for iy in range(rows):
        for ix in range(columns):
            root = _find(parent, iy * columns + ix)
            if root == open_root:
                continue
            held = extents.get(root)
            if held is None:
                extents[root] = [ix, iy, ix + 1, iy + 1, 1]
            else:
                held[0], held[1] = min(held[0], ix), min(held[1], iy)
                held[2], held[3] = max(held[2], ix + 1), max(held[3], iy + 1)
                held[4] += 1
    names: dict[int, int] = {}
    spans: list[tuple[int, int, int, int]] = []
    for root, (ix0, iy0, ix1, iy1, boxes) in extents.items():
        if (ix1 - ix0) * (iy1 - iy0) == boxes:  # a rectangle; any other shape is no cell
            names[root] = len(spans)
            spans.append((ix0, iy0, ix1, iy1))
    region = [
        [names.get(_find(parent, iy * columns + ix), _OUTSIDE) for ix in range(columns)]
        for iy in range(rows)
    ]
    return spans, region


def _grid(level: Sequence[Rule], upright: Sequence[Rule]) -> Grid | None:
    """The grid a group of meeting rules draws, or None when they draw no table: fewer than two
    rows or columns, a side that is neither ruled nor open, or closed cells over too little of
    the area (a chart, a diagram of boxes)."""
    xs, ys = _positions(upright, level), _positions(level, upright)
    columns, rows = len(xs) - 1, len(ys) - 1
    if columns < 2 or rows < 2:
        return None
    if columns > MAX_SIDE or rows > MAX_SIDE or columns * rows > MAX_CELLS:
        raise _OverCapError
    across, down = _sides(level, ys, xs), _sides(upright, xs, ys)
    if across is None or down is None:
        return None
    _close_frame(across, down)
    spans, region = _regions(across, down)
    closed = sum((xs[ix1] - xs[ix0]) * (ys[iy1] - ys[iy0]) for ix0, iy0, ix1, iy1 in spans)
    if len(spans) < 2 or closed < _MIN_CLOSED * (xs[-1] - xs[0]) * (ys[-1] - ys[0]):
        return None
    return Grid(tuple(xs), tuple(ys), tuple(tuple(row) for row in region), tuple(spans))


def _overlap(one: Rect, other: Rect) -> bool:
    return one[0] < other[2] and other[0] < one[2] and one[1] < other[3] and other[1] < one[3]


def _band_ends(
    along: Sequence[float],
    across: Sequence[float],
    rules: Sequence[Rule],
    crossing: Sequence[Rule],
) -> tuple[float | None, float | None]:
    """The rule past each end of a grid that may close one more row, its cells not drawn: the
    nearest rule beyond that end, when it is as long as the grid is wide, no further off than
    twice the grid's tallest row, and no rule crosses the band between. `along` are the grid's
    positions on the axis the band lies past, `across` those on the other."""
    low, high = across[0], across[-1]
    reach = 2 * max(after - before for before, after in pairwise(along))
    under: Rule | None = None
    over: Rule | None = None
    for rule in rules:
        position, start, stop = rule
        if stop <= low + _EDGE_SLACK or start >= high - _EDGE_SLACK:
            continue  # beside the grid, not past its end
        if position < along[0] - _EDGE_SLACK and (under is None or position > under[0]):
            under = rule
        elif position > along[-1] + _EDGE_SLACK and (over is None or position < over[0]):
            over = rule
    ends: list[float | None] = []
    for rule, edge in ((under, along[0]), (over, along[-1])):
        if (
            rule is None
            or abs(rule[0] - edge) > reach
            or abs(rule[1] - low) > _EDGE_SLACK
            or abs(rule[2] - high) > _EDGE_SLACK
        ):
            ends.append(None)
            continue
        bottom, top = sorted((rule[0], edge))
        crossed = any(
            low - _EDGE_SLACK <= at <= high + _EDGE_SLACK
            and start < top - _EDGE_SLACK
            and stop > bottom + _EDGE_SLACK
            for at, start, stop in crossing
        )
        ends.append(None if crossed else rule[0])
    return ends[0], ends[1]


def _banded(grids: Sequence[Grid], level: Sequence[Rule], upright: Sequence[Rule]) -> list[Grid]:
    """Each grid with the bands past its sides that may hold its header row. A grid whose
    bands would reach into another grid, or into another grid's bands, is offered none."""
    offered: list[_Bands] = []
    reaches: list[Rect] = []
    for grid in grids:
        below, above = _band_ends(grid.ys, grid.xs, level, upright)
        left, right = _band_ends(grid.xs, grid.ys, upright, level)
        offered.append((left, below, right, above))
        reaches.append(
            (
                grid.xs[0] if left is None else left,
                grid.ys[0] if below is None else below,
                grid.xs[-1] if right is None else right,
                grid.ys[-1] if above is None else above,
            )
        )
    banded: list[Grid] = []
    for index, grid in enumerate(grids):
        alone = not any(
            other != index and _overlap(reaches[index], reach)
            for other, reach in enumerate(reaches)
        )
        keep = alone and offered[index] != _NO_BANDS
        banded.append(replace(grid, bands=offered[index]) if keep else grid)
    return banded


def find_grids(level: Sequence[Rule], upright: Sequence[Rule]) -> list[Grid]:
    """The closed grids that straight pieces draw. Empty when there are none, when a bound is
    passed, or when a coordinate is not finite. Two grids that overlap are both dropped."""
    if len(level) + len(upright) > MAX_RULE_PIECES:
        return []
    if not all(math.isfinite(value) for rule in (*level, *upright) for value in rule):
        return []
    h_rules, v_rules = _join(level), _join(upright)
    if len(h_rules) + len(v_rules) > MAX_RULES:
        return []
    grids: list[Grid] = []
    try:
        for h_group, v_group in _connected(h_rules, v_rules):
            if not h_group or not v_group:
                continue
            grid = _grid([h_rules[i] for i in h_group], [v_rules[i] for i in v_group])
            if grid is not None:
                grids.append(grid)
                if len(grids) > MAX_TABLES:
                    return []
    except _OverCapError:
        return []
    clear = [
        grid
        for grid in grids
        if not any(other is not grid and _overlap(grid.bbox, other.bbox) for other in grids)
    ]
    return _banded(clear, h_rules, v_rules)


def page_grids(page: pdfium.PdfPage) -> list[Grid]:
    """The closed ruled grids on a page; empty when there are none or the page is over a bound."""
    rules = page_rules(page)
    return [] if rules is None else find_grids(*rules)


# ------------------------------------------------------------------------- text in the grid


@dataclass(frozen=True, slots=True)
class Table:
    """One table ready to render: its cells with the spans expanded, or, for a two-column
    label and value table, its lines already rendered. `bands` holds the page-space rect of
    each line the table renders, in order."""

    cells: DocTable | None
    pairs: tuple[str, ...] = field(repr=False)
    bands: tuple[Rect, ...]


@dataclass(slots=True)
class _Held:
    """What one grid has collected while the page's lines are walked."""

    grid: Grid
    pieces: dict[int, list[Line]] = field(default_factory=dict[int, list[Line]], repr=False)
    doubtful: bool = False
    heading: list[int] = field(default_factory=lambda: [0, 0, 0, 0])  # +x, +y, -x, -y
    table: Table | None = None


@dataclass(slots=True)
class _Run:
    """Neighbouring characters of a line that lie in one cell, or outside every grid."""

    grid: int
    cell: int
    first: int  # offset of its first character in the line
    last: int
    rect: Rect  # the union of its characters' boxes
    head: Rect  # the box of its first character
    tail: Rect  # and of its last
    count: int = 1


def _locate(held: Sequence[_Held], rect: Rect) -> tuple[int, int]:
    """The grid and cell a character lies in, by the centre of its box; (-1, -1) outside every
    grid. A character that is in a grid but not inside one cell makes the grid doubtful."""
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    for index, entry in enumerate(held):
        grid = entry.grid
        left, bottom, right, top = grid.bbox
        if left <= cx <= right and bottom <= cy <= top:
            ix = min(max(bisect_right(grid.xs, cx) - 1, 0), len(grid.xs) - 2)
            iy = min(max(bisect_right(grid.ys, cy) - 1, 0), len(grid.ys) - 2)
            cell = grid.region[iy][ix]
            if cell == _OUTSIDE:
                entry.doubtful = True
                return index, _OUTSIDE
            ix0, iy0, ix1, iy1 = grid.spans[cell]
            if (
                rect[0] < grid.xs[ix0] - _STRADDLE
                or rect[2] > grid.xs[ix1] + _STRADDLE
                or rect[1] < grid.ys[iy0] - _STRADDLE
                or rect[3] > grid.ys[iy1] + _STRADDLE
            ):
                entry.doubtful = True
            return index, cell
        if (
            rect[2] - _STRADDLE > left
            and rect[0] + _STRADDLE < right
            and rect[3] - _STRADDLE > bottom
            and rect[1] + _STRADDLE < top
        ):
            entry.doubtful = True  # outside, but reaching in across the frame
    return _OUTSIDE, _OUTSIDE


def _runs(held: Sequence[_Held], marks: Sequence[Mark]) -> list[_Run]:
    """A line's characters as runs that lie in one cell (or outside every grid), and for each
    table which way its runs are written."""
    runs: list[_Run] = []
    for offset, rect in marks:
        grid, cell = _locate(held, rect)
        run = runs[-1] if runs else None
        if run is not None and run.grid == grid and run.cell == cell:
            run.last, run.tail, run.count = offset, rect, run.count + 1
            run.rect = (
                min(run.rect[0], rect[0]),
                min(run.rect[1], rect[1]),
                max(run.rect[2], rect[2]),
                max(run.rect[3], rect[3]),
            )
        else:
            runs.append(_Run(grid, cell, offset, offset, rect, rect, rect))
    for run in runs:
        if run.grid == _OUTSIDE or run.count < 2:
            continue
        run_x = (run.tail[0] + run.tail[2]) - (run.head[0] + run.head[2])
        run_y = (run.tail[1] + run.tail[3]) - (run.head[1] + run.head[3])
        if abs(run_x) >= abs(run_y):
            held[run.grid].heading[0 if run_x >= 0 else 2] += run.count
        else:
            held[run.grid].heading[1 if run_y >= 0 else 3] += run.count
    return runs


def _band_is_cells(
    texts: Sequence[Sequence[Rect]], lines: Sequence[float], *, upright: bool
) -> bool:
    """Whether the characters in a band sit as the cells of a row whose column lines are not
    drawn: text in two columns or more, every character inside its own column, and at each
    column line with text on both sides a gap that is no mere space between words: at least
    as wide as the letters are tall, and half as wide again as the widest gap between two
    neighbours inside a cell. A title set across the band fails: it crosses a column line, or
    a line falls on a space like its other spaces.

    `texts` are the boxes of the band's characters, one list per text line, in the order
    written; `lines` are the grid's positions across the band; `upright` tells a band beside
    the grid from one above or below it."""
    sizes = sorted(max(rect[2] - rect[0], rect[3] - rect[1]) for text in texts for rect in text)
    if not sizes:
        return False
    widest = sizes[len(sizes) // 2]  # the gap a column line needs: a letter's height
    first: dict[int, float] = {}
    last: dict[int, float] = {}
    for text in texts:
        before: tuple[int, float] | None = None
        for rect in text:
            start, stop = (rect[1], rect[3]) if upright else (rect[0], rect[2])
            column = min(max(bisect_right(lines, (start + stop) / 2) - 1, 0), len(lines) - 2)
            if start < lines[column] - _STRADDLE or stop > lines[column + 1] + _STRADDLE:
                return False
            if before is not None and before[0] == column:
                widest = max(widest, 1.5 * (start - before[1]))
            before = (column, stop)
            first[column] = min(first.get(column, start), start)
            last[column] = max(last.get(column, stop), stop)
    if len(first) < 2:
        return False
    return all(first[column] - last[column - 1] >= widest for column in first if column - 1 in last)


def _grown(grid: Grid, side: int, at: float) -> Grid:
    """The grid with one more row (or column) of boxes past one side, each box a cell of its
    own: the header row whose cells are not ruled. Sides are 0 left, 1 bottom, 2 right, 3 top."""
    columns, rows = len(grid.xs) - 1, len(grid.ys) - 1
    by_x, by_y = int(side == 0), int(side == 1)
    spans = [(ix0 + by_x, iy0 + by_y, ix1 + by_x, iy1 + by_y) for ix0, iy0, ix1, iy1 in grid.spans]
    region = [list(row) for row in grid.region]
    count = len(spans)
    xs, ys = grid.xs, grid.ys
    if side in (1, 3):
        iy = 0 if side == 1 else rows
        region.insert(iy, list(range(count, count + columns)))
        spans.extend((ix, iy, ix + 1, iy + 1) for ix in range(columns))
        ys = (at, *ys) if side == 1 else (*ys, at)
    else:
        ix = 0 if side == 0 else columns
        for iy, row in enumerate(region):
            row.insert(ix, count + iy)
        spans.extend((ix, iy, ix + 1, iy + 1) for iy in range(rows))
        xs = (at, *xs) if side == 0 else (*xs, at)
    return Grid(xs, ys, tuple(tuple(row) for row in region), tuple(spans))


def _with_header_band(grid: Grid, lines: Sequence[MarkedLine], rotation: int) -> Grid:
    """The grid with the band on its header side taken in as a row, when the band's text sits
    as cells there; otherwise the grid as it is, and the band's text stays flat. The header
    side is the one the page's rotation shows on top."""
    side = _HEADER_SIDE.get(rotation % 360, 3)
    at = grid.bands[side]
    if at is None:
        return grid
    upright = side in (0, 2)
    across, along = (grid.ys, grid.xs) if upright else (grid.xs, grid.ys)
    if len(along) > MAX_SIDE or len(along) * (len(across) - 1) > MAX_CELLS:
        return grid  # one more row would pass a bound
    left, bottom, right, top = grid.bbox
    band: Rect = (
        (at, bottom, left, top),
        (left, at, right, bottom),
        (right, bottom, at, top),
        (left, top, right, at),
    )[side]
    texts = [
        [
            rect
            for _, rect in marks
            if band[0] <= (rect[0] + rect[2]) / 2 <= band[2]
            and band[1] <= (rect[1] + rect[3]) / 2 <= band[3]
        ]
        for _, marks in lines
    ]
    return _grown(grid, side, at) if _band_is_cells(texts, across, upright=upright) else grid


_Piece = tuple[int, int, int, int, Rect | None]  # grid, cell, start, end (exclusive), rect


def _cut(held: Sequence[_Held], text: str, marks: Sequence[Mark]) -> list[_Piece]:
    """A line cut into pieces, each in one cell or outside every grid. Every character of the
    line is in exactly one piece. A cut falls on white space; where there is none between two
    runs, a word would be split, and the grids on both sides are doubtful."""
    runs = _runs(held, marks)
    if not runs:
        return [(_OUTSIDE, _OUTSIDE, 0, len(text), None)]
    pieces: list[_Piece] = []
    start = 0
    for index, run in enumerate(runs):
        if index + 1 == len(runs):
            pieces.append((run.grid, run.cell, start, len(text), run.rect))
            break
        following = runs[index + 1]
        end = following.first
        for at in range(run.last + 1, following.first):
            if text[at].isspace():
                end = at
                break
        else:
            for side in (run.grid, following.grid):
                if side != _OUTSIDE:
                    held[side].doubtful = True
        pieces.append((run.grid, run.cell, start, end, run.rect))
        start = end
    return pieces


def _turned(rect: Rect, turn: int) -> Rect:
    """A page-space rect as it lies when the table's text reads left to right."""
    left, bottom, right, top = rect
    if turn == 90:  # written up the page
        return (bottom, -right, top, -left)
    if turn == 180:
        return (-right, -top, -left, -bottom)
    if turn == 270:  # written down the page
        return (-top, left, -bottom, right)
    return rect


def _turn(heading: Sequence[int], rotation: int) -> int:
    """How a table is turned, from the way most of its characters are written. Text written
    right to left is turned only on a page that is itself upside down: otherwise it is a
    right-to-left script, whose rows still run down the page."""
    if not any(heading):
        return rotation % 360 if rotation % 360 in (90, 180, 270) else 0
    best = max(range(4), key=lambda way: heading[way])
    if best == 1:
        return 90
    if best == 3:
        return 270
    return 180 if best == 2 and rotation % 360 == 180 else 0


def _axes(grid: Grid, turn: int) -> tuple[list[int], list[int], bool]:
    """The grid's boxes in reading order: the box index of each row from the top and of each
    column from the left, and whether the rows run along x (a table turned on its side)."""
    columns, rows = list(range(len(grid.xs) - 1)), list(range(len(grid.ys) - 1))
    if turn == 90:
        return columns, rows, True
    if turn == 270:
        return columns[::-1], rows[::-1], True
    if turn == 180:
        return rows, columns[::-1], False
    return rows[::-1], columns, False


def _lossless(
    rows: Sequence[Sequence[str]], owner: Sequence[Sequence[int]], header_rows: int
) -> bool:
    """Whether the row renderer keeps every header cell: a header is rendered only beside a
    value, a level that repeats is rendered once, and a label's trailing punctuation is
    replaced by one colon."""
    body = rows[header_rows:]
    labels = stack_headers(rows[:header_rows])
    for column, label in enumerate(labels):
        if not label:
            continue
        if not any(row[column].strip() for row in body):
            return False  # a header over an empty column would vanish
        seen: dict[str, int] = {}
        for index in range(header_rows):
            level = " ".join(rows[index][column].split())
            if level and seen.setdefault(level, owner[index][column]) != owner[index][column]:
                return False  # two different header cells with the same text
        if not _label_kept(label):
            return False
    return True


def _label_kept(label: str) -> bool:
    """Whether cleaning a label for `label: value` loses nothing but white space: the label
    ends in nothing, or in the one colon the renderer writes back."""
    written, cleaned = "".join(label.split()), "".join(clean_key(label).split())
    return written in (cleaned, f"{cleaned}:")


def _pair_lines(rows: Sequence[Sequence[str]]) -> tuple[str, ...]:
    """A two-column label and value table as one `label: value` line per row, in the shape
    `key_value_rows` gives, but built here so that nothing is rewritten: a value keeps its
    line breaks, as a value under a header does, and a label that ends in more than a colon
    (`Consumer No :-`) is written as it stands, with its value after it."""
    lines: list[str] = []
    for key, value in rows:
        if not value.strip():
            lines.append(key.strip())
        elif _label_kept(key):
            lines.append(render_row([clean_key(key)], [value]))
        else:
            lines.append(f"{key.strip()} {value.strip()}")
    return tuple(lines)


def _table(entry: _Held, rotation: int, join: Callable[[Sequence[Line]], str]) -> Table | None:
    """The table a grid's collected text makes, or None when it makes none: fewer than two rows
    or columns with text, a cell that reads like a page of text, or a header that the row
    renderer would not keep."""
    grid = entry.grid
    turn = _turn(entry.heading, rotation)
    row_boxes, column_boxes, sideways = _axes(grid, turn)
    row_of = {box: index for index, box in enumerate(row_boxes)}
    column_of = {box: index for index, box in enumerate(column_boxes)}
    placed: list[tuple[int, int, int, int, int, str]] = []  # r0, r1, c0, c1, cell, text
    for cell, lines in entry.pieces.items():
        if len(lines) > MAX_CELL_LINES:
            return None
        ix0, iy0, ix1, iy1 = grid.spans[cell]
        along = (ix0, ix1 - 1) if sideways else (iy0, iy1 - 1)
        across = (iy0, iy1 - 1) if sideways else (ix0, ix1 - 1)
        r0, r1 = sorted((row_of[along[0]], row_of[along[1]]))
        c0, c1 = sorted((column_of[across[0]], column_of[across[1]]))
        turned = [(part, None if rect is None else _turned(rect, turn)) for part, rect in lines]
        placed.append((r0, r1 + 1, c0, c1 + 1, cell, join(turned)))
    # Rows and columns that hold no text (the sliver inside a double rule, an empty band) are
    # left out, so the first row with text is the header.
    kept_rows = sorted({row for r0, r1, _, _, _, _ in placed for row in range(r0, r1)})
    kept_columns = sorted({col for _, _, c0, c1, _, _ in placed for col in range(c0, c1)})
    if len(kept_rows) < 2 or len(kept_columns) < 2:
        return None
    new_row = {row: index for index, row in enumerate(kept_rows)}
    new_column = {col: index for index, col in enumerate(kept_columns)}
    rows = [[""] * len(kept_columns) for _ in kept_rows]
    first = [[""] * len(kept_columns) for _ in kept_rows]  # a merged cell in its first column
    owner = [[_OUTSIDE] * len(kept_columns) for _ in kept_rows]
    deep = [False] * len(kept_rows)  # rows with a cell merged across, or running on below
    for r0, r1, c0, c1, cell, text in placed:
        for row in range(r0, r1):
            deep[new_row[row]] = deep[new_row[row]] or c1 - c0 > 1 or row + 1 < r1
            first[new_row[row]][new_column[c0]] = text
            for column in range(c0, c1):
                rows[new_row[row]][new_column[column]] = text
                owner[new_row[row]][new_column[column]] = cell
    bands = [_band(grid, row_boxes[row], sideways=sideways) for row in kept_rows]
    if len(kept_columns) == 2 and key_value_rows(first, header_possible=True) is not None:
        return Table(None, _pair_lines(first), tuple(bands))  # labels and values, no header
    # A row under the header is more header only where the grid says so: the row above it
    # holds a merged cell. `subheader_rows` alone would take every row without a number.
    most, header_rows = subheader_rows(rows, deep[0]), 1
    while header_rows < most and deep[header_rows - 1]:
        header_rows += 1
    if not _lossless(rows, owner, header_rows):
        return None
    cells = DocTable(tuple(tuple(row) for row in rows), header_rows)
    return Table(cells, (), tuple(bands[header_rows:]))


def _band(grid: Grid, box: int, *, sideways: bool) -> Rect:
    """The page-space rect of one row of the grid, from side to side."""
    if sideways:
        return (grid.xs[box], grid.ys[0], grid.xs[box + 1], grid.ys[-1])
    return (grid.xs[0], grid.ys[box], grid.xs[-1], grid.ys[box + 1])


def _piece_line(text: str, piece: _Piece) -> Line:
    """The text of a piece that stays in the flat lines. A piece that is the whole line is the
    line untouched; a side that was cut loses the white space at the cut."""
    _, _, start, end, rect = piece
    part = text[start:end]
    if start > 0:
        part = part.lstrip()
    if end < len(text):
        part = part.rstrip()
    return part, rect


def _merge_rects(one: Rect | None, other: Rect | None) -> Rect | None:
    if one is None or other is None:
        return one or other
    return (
        min(one[0], other[0]),
        min(one[1], other[1]),
        max(one[2], other[2]),
        max(one[3], other[3]),
    )


def lay_out(
    grids: Sequence[Grid],
    lines: Sequence[MarkedLine],
    rotation: int,
    join: Callable[[Sequence[Line]], str],
) -> list[list[Line] | Table] | None:
    """A page's lines with the text of each table taken out, in reading order: runs of flat
    lines, and each table where its first text was. None when no table is kept, and then the
    page is read flat.

    `lines` are the page's text lines in reading order, each with the boxes of its characters;
    `join` makes one cell's text of its lines, as the flat reader joins lines into a paragraph.
    A line that lies wholly outside the kept tables is returned as it came. A run of flat lines
    ends wherever table text was taken out, so lines the table kept apart are never joined.
    """
    held = [_Held(_with_header_band(grid, lines, rotation)) for grid in grids]
    cuts = [_cut(held, text, marks) for text, marks in lines]
    for (text, _), pieces in zip(lines, cuts, strict=True):
        for piece in pieces:
            grid, cell, start, end, rect = piece
            if _OUTSIDE not in (grid, cell):
                held[grid].pieces.setdefault(cell, []).append((text[start:end].strip(), rect))
    for entry in held:
        if not entry.doubtful and len(entry.pieces) > 1:
            entry.table = _table(entry, rotation, join)
    if not any(entry.table is not None for entry in held):
        return None
    return _assemble(lines, cuts, [entry.table for entry in held])


def _assemble(
    lines: Sequence[MarkedLine], cuts: Sequence[Sequence[_Piece]], tables: Sequence[Table | None]
) -> list[list[Line] | Table]:
    """The page in reading order: runs of flat lines, and each kept table where its first text
    was. Neighbouring pieces of a line that stay flat are one piece again, and a line with
    nothing taken out is the line as it came."""
    layout: list[list[Line] | Table] = []
    run: list[Line] = []
    emitted: set[int] = set()
    for (text, marks), pieces in zip(lines, cuts, strict=True):
        flat: _Piece | None = None
        for piece in pieces:
            table = None if piece[0] == _OUTSIDE else tables[piece[0]]
            if table is None:
                flat = piece if flat is None else _joined(flat, piece)
                continue
            if flat is not None:
                run.append(_piece_line(text, flat))
                flat = None
            if run:  # table text was taken out here: the flat lines before it end their run
                layout.append(run)
                run = []
            if piece[0] not in emitted:
                emitted.add(piece[0])
                layout.append(table)
        if flat is not None:
            whole = flat[2] == 0 and flat[3] == len(text)
            run.append((text, _line_rect(marks)) if whole else _piece_line(text, flat))
    if run:
        layout.append(run)
    return layout


def _joined(one: _Piece, other: _Piece) -> _Piece:
    """Two neighbouring pieces of a line as one flat piece."""
    return (_OUTSIDE, _OUTSIDE, one[2], other[3], _merge_rects(one[4], other[4]))


def _line_rect(marks: Sequence[Mark]) -> Rect | None:
    """The union of a line's character boxes, None when it has none."""
    if not marks:
        return None
    return (
        min(rect[0] for _, rect in marks),
        min(rect[1] for _, rect in marks),
        max(rect[2] for _, rect in marks),
        max(rect[3] for _, rect in marks),
    )


# ------------------------------------------------------------------------------- rendering


def table_blocks(
    tables: Sequence[Table], page: int, page_box: Sequence[float], rotation: int
) -> list[list[Block]]:
    """The TABLE blocks of each table on one page: one per rendered row, with the row's box.

    The rows go through `blocks_from_docir` in one call, so the tables of a page share one
    output allowance, as an OCR page's tables do. Raises `IngestionError` (TOO_LARGE) when
    they would render more than that, and `ValueError` when the renderer gives other rows than
    the tables hold; both mean the page is read flat.
    """
    with_cells = [table for table in tables if table.cells is not None]
    rendered, _ = blocks_from_docir(
        [
            DocBlock(f"t{order}", page, order, DocKind.TABLE, "", table=table.cells)
            for order, table in enumerate(with_cells)
        ]
    )
    out: list[list[Block]] = []
    at = 0
    for table in tables:
        if table.cells is None:
            texts = list(table.pairs)
        else:
            taken = rendered[at : at + len(table.bands)]
            at += len(table.bands)
            if any(block.kind is not BlockKind.TABLE for block in taken):
                raise ValueError("pdf table rendered as something else")
            texts = [block.text for block in taken]
        if len(texts) != len(table.bands):
            raise ValueError("pdf table rows and rendered lines differ")
        blocks: list[Block] = []
        for text, band in zip(texts, table.bands, strict=True):
            box = pdf_box(page, band, page_box, rotation)
            blocks.append(Block(BlockKind.TABLE, text, page, boxes=() if box is None else (box,)))
        out.append(blocks)
    if at != len(rendered):
        raise ValueError("pdf table rows and rendered lines differ")
    return out
