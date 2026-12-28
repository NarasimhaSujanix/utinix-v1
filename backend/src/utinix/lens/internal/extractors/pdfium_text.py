"""PDF text layer through PDFium: paragraphs and ruled tables per page, plus per-page facts.

This reads the text layer only. PDFium reports a page's text as lines (one rect each); lines
that sit close below one another join into a paragraph, so a citation names a readable unit and
not one physical line. Text that lies inside a ruled grid becomes TABLE blocks, one per row with
each value beside its header (`pdf_tables`); everything else on the page is read as before, and
so is the whole page whenever a grid is in any doubt. Page facts come from `pdf_facts`, so
`check_text_layer` can tell a scanned page from a text page whichever extractor produced the
text.

Payloads are untrusted. Every PDFium handle is closed deterministically, every failure is an
`IngestionError` whose message never carries the document or PDFium's own text (invariant I-1),
and nothing from the file's metadata reaches `DocumentMeta.title`.
"""

# pypdfium2 ships no usable type information, so pyright strict cannot see through its API.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Final

import pypdfium2 as pdfium

from utinix.lens.internal.boxes import pdf_box
from utinix.lens.internal.extractors.pdf_facts import pdf_page_facts
from utinix.lens.internal.extractors.pdf_tables import (
    FINDER_ERRORS,
    Mark,
    MarkedLine,
    Table,
    lay_out,
    page_grids,
    table_blocks,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, Box, DocumentMeta, ParsedDocument

_CLAIMED: Final = frozenset({"application/pdf"})
# A line whose top is within this share of the previous line's height is on the same line.
_SAME_LINE: Final = 0.5
# A line starting this far below the previous one (in line heights) continues its paragraph.
_MAX_GAP: Final = 0.9
_MAX_OVERLAP: Final = 0.2
# Hard bounds on hostile input: characters on one page, and pages in one document.
_MAX_PAGE_CHARS: Final = 200_000
_MAX_PAGES: Final = 10_000

_Rect = tuple[float, float, float, float]  # left, bottom, right, top in page space
_Line = tuple[str, _Rect | None]  # a line of text and its rect, None when no character has one


def _union(boxes: list[_Rect]) -> _Rect | None:
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _marked_lines(page: pdfium.PdfPage) -> list[MarkedLine]:
    """The page's text lines as PDFium orders them, each with the boxes of its characters and
    where in the line each one is. A character with no box has no entry (never a guess).

    One pass: the text is read once and split at PDFium's line breaks, and each character's box
    is read once, so the cost is linear in the page's characters (a hostile page cannot make it
    super-linear).
    """
    textpage = page.get_textpage()
    try:
        count = textpage.count_chars()
        if count > _MAX_PAGE_CHARS:
            raise IngestionError(FailureReason.TOO_LARGE, "pdf_page_text_too_large")
        text = textpage.get_text_range()
        lines: list[MarkedLine] = []
        marks: list[Mark] = []
        current: list[str] = []

        def flush() -> None:
            nonlocal marks
            line = "".join(current)
            current.clear()
            if line.strip():
                lines.append((line, marks))
            marks = []

        # `get_text_range` yields one string character per PDFium character, with "\r\n" for a
        # line break; the box of a character is read by its index in that same stream.
        for index, char in enumerate(text):
            if char in "\r\n":
                if char == "\n" or not text.startswith("\n", index + 1):
                    flush()
                continue
            current.append(char)
            if not char.isspace():
                left, bottom, right, top = textpage.get_charbox(index)
                if right > left or top > bottom:
                    marks.append((len(current) - 1, (left, bottom, right, top)))
        flush()
        return lines
    finally:
        textpage.close()


def _line(line: MarkedLine) -> _Line:
    """A line's text with the union of its character boxes, or None when none of its characters
    has a box."""
    text, marks = line
    return text, _union([rect for _, rect in marks])


def reading_order(lines: Sequence[_Line], rotation: int) -> list[_Line]:
    """Put the lines of a turned page in reading order.

    PDFium orders a page's text by how it is displayed. On a /Rotate 90 page whose stream text is
    not itself turned, the lines run down the displayed page and PDFium returns them last first,
    so no line is close enough to the next to join. The text is read in page space instead:
    top to bottom, and left to right within a line. Only a turned page whose lines are mostly
    wider than tall is reordered: text drawn turned in the stream, or an upright page, already
    comes in the right order.
    """
    return [lines[index] for index in _reading_indexes(lines, rotation)]


def _reading_indexes(lines: Sequence[_Line], rotation: int) -> list[int]:
    """`reading_order` as the order to take the lines in."""
    if rotation % 360 not in (90, 270) or len(lines) < 2:
        return list(range(len(lines)))
    placed = [(index, rect) for index, (_, rect) in enumerate(lines) if rect is not None]
    if len(placed) != len(lines):
        return list(range(len(lines)))  # a line with no position cannot be placed
    wide = sum(1 for _, r in placed if r[2] - r[0] >= r[3] - r[1])
    if wide * 2 <= len(placed):
        return list(range(len(lines)))
    by_top = sorted(placed, key=lambda line: -line[1][3])
    ordered: list[tuple[int, _Rect]] = []
    band: list[tuple[int, _Rect]] = []
    for line in by_top:
        if band:
            head = band[0][1]
            if abs(line[1][3] - head[3]) >= max(head[3] - head[1], 1.0) * _SAME_LINE:
                ordered.extend(sorted(band, key=lambda item: item[1][0]))
                band = []
        band.append(line)
    ordered.extend(sorted(band, key=lambda item: item[1][0]))
    return [index for index, _ in ordered]


def _group(lines: Sequence[_Line]) -> list[_Line]:
    """Group lines into paragraphs: the text and the union of the rects that are known.

    A line with no rect cannot be placed, so it continues the paragraph above and adds nothing
    to its box.
    """
    groups: list[tuple[list[str], list[_Rect]]] = []
    for text, rect in lines:
        if groups:
            texts, rects = groups[-1]
            if rect is None or not rects:
                texts.append(text)
                if rect is not None:
                    rects.append(rect)
                continue
            prev = rects[-1]
            height = max(prev[3] - prev[1], 1.0)
            if abs(rect[3] - prev[3]) < height * _SAME_LINE:
                texts[-1] = f"{texts[-1]} {text}"
                rects.append(rect)
                continue
            if -height * _MAX_OVERLAP <= prev[1] - rect[3] <= height * _MAX_GAP:
                texts.append(text)
                rects.append(rect)
                continue
        groups.append(([text], [] if rect is None else [rect]))
    return [("\n".join(t.strip("\r\n") for t in texts), _union(rects)) for texts, rects in groups]


def group_lines(lines: Sequence[_Line]) -> list[str]:
    """Group lines into paragraphs. A wrapped line joins with a newline so that normalisation
    can repair hyphenation; a second run on the same line joins with a space."""
    return [text for text, _ in _group(lines)]


def _visible_box(page: pdfium.PdfPage) -> _Rect:
    """The crop box inside the media box, as the file declares them.

    Not `get_bbox`: PDFium swaps a zero-area media box for a letter page there, which would
    place boxes on a page the file never described.
    """
    crop = page.get_cropbox() or (0.0, 0.0, 0.0, 0.0)
    media = page.get_mediabox() or (0.0, 0.0, 0.0, 0.0)
    return (
        max(crop[0], media[0]),
        max(crop[1], media[1]),
        min(crop[2], media[2]),
        min(crop[3], media[3]),
    )


def _paragraphs(lines: Sequence[_Line], number: int, page_box: _Rect, rotation: int) -> list[Block]:
    """Lines joined into paragraphs, each with its 0-1 box in the orientation the page is
    shown in."""
    blocks: list[Block] = []
    for text, rect in _group(lines):
        box = None if rect is None else pdf_box(number, rect, page_box, rotation)
        boxes: tuple[Box, ...] = () if box is None else (box,)
        blocks.append(Block(BlockKind.PARAGRAPH, text, number, boxes=boxes))
    return blocks


def _cell_text(lines: Sequence[_Line]) -> str:
    """The lines of one table cell as its text, joined as the lines of a paragraph are."""
    return "\n".join(text for text, _ in _group(lines))


def _with_tables(
    page: pdfium.PdfPage,
    number: int,
    lines: Sequence[MarkedLine],
    page_box: _Rect,
    rotation: int,
) -> list[Block] | None:
    """The page's blocks with each ruled table as TABLE rows where its text was, or None when
    the page has no table to keep and is read flat. Anything that goes wrong inside the table
    finder means the same: a table is never a reason to fail a document."""
    try:
        grids = page_grids(page)
        if not grids:
            return None
        layout = lay_out(grids, lines, rotation, _cell_text)
        if layout is None:
            return None
        tables = [item for item in layout if isinstance(item, Table)]
        rendered = iter(table_blocks(tables, number, page_box, rotation))
    except FINDER_ERRORS:
        return None
    blocks: list[Block] = []
    for item in layout:
        if isinstance(item, Table):
            blocks.extend(next(rendered))
        else:
            blocks.extend(_paragraphs(item, number, page_box, rotation))
    return blocks


def _page_blocks(page: pdfium.PdfPage, number: int, *, tables: bool = True) -> list[Block]:
    """One page's paragraphs and table rows, each with its 0-1 box in the orientation the page
    is shown in. Without `tables` the page is read flat, as it is when it has no ruled table."""
    rotation, page_box = page.get_rotation(), _visible_box(page)
    marked = _marked_lines(page)
    lines = [_line(line) for line in marked]
    order = _reading_indexes(lines, rotation)
    if tables:
        tabled = _with_tables(page, number, [marked[index] for index in order], page_box, rotation)
        if tabled is not None:
            return tabled
    return _paragraphs([lines[index] for index in order], number, page_box, rotation)


class PdfiumTextExtractor:
    """Handles ``application/pdf`` via PDFium's text layer. No OCR.

    `tables=False` turns the ruled-table finder off: every page is read as flat paragraphs.
    """

    def __init__(self, *, tables: bool = True) -> None:
        self._tables = tables

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        facts = pdf_page_facts(payload)  # opens, so a locked or damaged file fails here, typed
        if len(facts) > _MAX_PAGES:
            raise IngestionError(FailureReason.TOO_LARGE, "pdf_too_many_pages")
        blocks: list[Block] = []
        try:
            document = pdfium.PdfDocument(payload)
        except pdfium.PdfiumError:
            raise IngestionError(FailureReason.CORRUPT, "pdf_open_failed") from None
        try:
            for index in range(len(document)):
                page = document[index]
                try:
                    blocks.extend(_page_blocks(page, index + 1, tables=self._tables))
                finally:
                    page.close()
        except pdfium.PdfiumError:
            raise IngestionError(FailureReason.CORRUPT, "pdf_page_failed") from None
        finally:
            document.close()
        return ParsedDocument(
            meta=replace(meta, page_count=len(facts)),
            blocks=tuple(blocks),
            pages=facts,
        )
