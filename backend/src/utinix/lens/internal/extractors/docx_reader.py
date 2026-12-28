"""The body of a DOCX as Lens blocks, read the way Word shows it (KN-06).

Built on the stdlib ElementTree trees that `DocxExtractor` parses with defusedxml, so this module
never parses untrusted XML itself. Every walk is iterative except table and text-box nesting,
which share one depth cap (a crafted nesting is a typed CORRUPT, never a RecursionError). Beyond
plain paragraphs it keeps what Word shows and a naive reader drops: content controls, tracked
insertions (deleted text, deleted paragraphs and field codes are left out), text boxes (read after
their anchor paragraph), nested tables (flattened into their cell), merged table cells and two-row
headers, and Word's automatic numbering ("3.2.1", "(a)", "Annexure A"), which is the clause
citation. The numbers reach both the block text and the breadcrumbs.

Header and footer parts are not in the body and are never read: running page furniture would
repeat in every chunk. Known gap: a number or date that lives only there is not indexed. Nothing
here logs: text is document content (I-1).

Pictures are not read here, only located: each `a:blip r:embed` inside a `w:drawing` (inline or
anchored) is reported in `DocxReader.pictures` by its relationship id, placed after the block of
the paragraph that anchors it (after the whole table when that paragraph is in a cell). Legacy
VML pictures (`w:pict`) and linked pictures (`r:link`) are not reported.
"""

from __future__ import annotations

import re
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from xml.etree.ElementTree import Element

from utinix.lens.internal.extractors.docx_numbering import DocxNumbering, resolve
from utinix.lens.internal.extractors.rows import (
    render_rows,
    stack_headers,
    subheader_rows,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"

# Subtrees whose text is not the paragraph's: deleted and moved-away text, field codes, text
# boxes (their own paragraphs), the Fallback copy of an AlternateContent and properties.
_NOT_TEXT = frozenset(
    W + name for name in ("del", "moveFrom", "delText", "instrText", "txbxContent", "pPr", "rPr")
) | {_MC + "Fallback", W + "fldData"}
_WRAPPERS = frozenset(W + name for name in ("sdt", "sdtContent", "customXml", "smartTag"))
_P, _TBL, _TR, _TC = W + "p", W + "tbl", W + "tr", W + "tc"
_DRAWING, _TEXT_BOX = W + "drawing", W + "txbxContent"
# Not what Word shows: a tracked deletion or move-away, and the VML copy of a drawing.
_NOT_SHOWN = frozenset({W + "del", W + "moveFrom", _MC + "Fallback"})
_EMU_DIGITS = 12  # a page is at most 20,116,800 EMU a side; longer is not a measure
_MAX_SPAN = 64  # a crafted gridSpan cannot make a row millions of cells wide
_MAX_SPAN_DIGITS = 4
_MAX_NESTING = 16  # tables and text boxes together
_STYLE_CHAIN_MAX = 32

_NUMBERED = re.compile(r"^\s*((?:\d{1,3}\.)*\d{1,3})\.?(?=[\s:)\-]|$)")
_NAMED = re.compile(
    r"^\s*(?:annexure|annex|appendix|schedule|chapter|part)\s+\w{1,6}(?=[\s:.)\-]|$)", re.I
)
_SUBCLAUSE = re.compile(r"^\s*\((?:[a-z]{1,2}|[ivxl]{1,5})\)(?=\s|$)", re.I)
_QUANTITY = re.compile(
    r"\s*(?:%|(?:kv|kva|kw|kwh|mw|mwh|mva|hp|v|w|a|units?|days?|months?|years?|hours?|rs\.?)\b)",
    re.I,
)
_HEADING = re.compile(r"heading\s*(\d)$", re.I)


@dataclass(frozen=True, slots=True)
class _Style:
    name: str
    based_on: str | None
    ppr: Element | None


def _val(node: Element | None) -> str | None:
    return node.get(W + "val") if node is not None else None


def read_styles(root: Element | None) -> dict[str, _Style]:
    """styleId -> name, basedOn and paragraph properties; no styles part gives an empty map."""
    styles: dict[str, _Style] = {}
    for node in root.iter(W + "style") if root is not None else ():
        style_id = node.get(W + "styleId")
        if style_id is not None:
            name = _val(node.find(W + "name")) or style_id
            styles[style_id] = _Style(name, _val(node.find(W + "basedOn")), node.find(W + "pPr"))
    return styles


def _preorder(
    root: Element, skip: frozenset[str], stop: frozenset[str] = frozenset()
) -> Iterator[Element]:
    """Descendants in document order without recursion. `skip` subtrees are left out whole;
    `stop` elements are yielded but not entered."""
    stack = [iter(root)]
    while stack:
        for child in stack[-1]:
            if child.tag in skip:  # comments never reach the tree: the parser drops them
                continue
            yield child
            if child.tag not in stop:
                stack.append(iter(child))
                break
        else:
            stack.pop()


def _items(container: Element, wanted: frozenset[str]) -> Iterator[Element]:
    """Children with a `wanted` tag in order, looking through content controls, custom XML and
    AlternateContent (its Choice, else its Fallback)."""
    stack = [iter(container)]
    while stack:
        for child in stack[-1]:
            tag = child.tag
            if tag in wanted:
                yield child
            elif tag == _MC + "AlternateContent":
                pick = child.find(_MC + "Choice")
                pick = child.find(_MC + "Fallback") if pick is None else pick
                if pick is not None:
                    stack.append(iter(pick))
                    break
            elif tag in _WRAPPERS:
                stack.append(iter(child))
                break
        else:
            stack.pop()


def paragraph_text(paragraph: Element) -> str:
    """The text Word shows: every w:t in order, tracked insertions, hyperlinks, field results
    and inline content controls included; deletions and field codes not."""
    out: list[str] = []
    for node in _preorder(paragraph, _NOT_TEXT):
        if node.tag == W + "t":
            out.append(node.text or "")
        elif node.tag in (W + "tab", W + "br", W + "cr"):
            out.append(" ")
        elif node.tag == W + "noBreakHyphen":
            out.append("-")
    return " ".join("".join(out).split())


def _text_boxes(paragraph: Element) -> Iterator[Element]:
    skip = frozenset({_MC + "Fallback"})
    return (
        n
        for n in _preorder(paragraph, skip, frozenset({W + "txbxContent"}))
        if n.tag == W + "txbxContent"
    )


def _emu(raw: str | None) -> int | None:
    if raw is None or not (raw.isascii() and raw.isdigit()) or len(raw) > _EMU_DIGITS:
        return None
    return int(raw)


def _drawing_extent(drawing: Element) -> tuple[int, int] | None:
    """The size a drawing is shown at (`wp:extent` of its inline or anchor frame), in EMU."""
    for frame in drawing:
        size = frame.find(_WP + "extent")
        if size is not None:
            across, down = _emu(size.get("cx")), _emu(size.get("cy"))
            return (across, down) if across and down else None
    return None


def drawing_pictures(paragraph: Element) -> Iterator[tuple[str, tuple[int, int] | None]]:
    """The relationship id of each picture embedded in the paragraph's own drawings, in order,
    with the size the drawing is shown at when it holds that one picture alone. Text boxes are
    not entered: their paragraphs are read in their own right."""
    for node in _preorder(paragraph, _NOT_SHOWN, frozenset({_DRAWING, _TEXT_BOX})):
        if node.tag != _DRAWING:
            continue
        inside = _preorder(node, _NOT_SHOWN, frozenset({_TEXT_BOX}))
        found = [
            rid for part in inside if part.tag == _A + "blip" and (rid := part.get(_R + "embed"))
        ]
        extent = _drawing_extent(node) if len(found) == 1 else None
        for rid in found:
            yield rid, extent


def _deleted(ppr: Element | None) -> bool:
    """A paragraph Word's final view removes: its paragraph mark is a tracked deletion or
    move-away (it merges into the next one). Deleted runs under a kept mark leave an empty
    paragraph that still holds its number."""
    mark = ppr.find(W + "rPr") if ppr is not None else None
    return mark is not None and (
        mark.find(W + "del") is not None or mark.find(W + "moveFrom") is not None
    )


def _span(props: Element | None, name: str, default: int) -> int:
    raw = _val(props.find(W + name)) if props is not None else None
    if raw is None or not (raw.isascii() and raw.isdigit()) or len(raw) > _MAX_SPAN_DIGITS:
        return default  # not a plain small number: int() on a huge digit run would raise
    return int(raw)


def _starts_clause(text: str) -> re.Match[str] | None:
    found = _NUMBERED.match(text)
    if found and "." not in found.group(1) and _QUANTITY.match(text, found.end()):
        return None  # a bare integer before a unit ("11 kV") is no clause; "3.3 A licensee" is
    return found


def clause_level(text: str, fallback: int, path: tuple[str, ...]) -> int:
    """`3` is 1, `3.2` is 2, `3.2.1` is 3; `(a)` sits under the current clause (beside a
    sibling `(b)`); an Annexure or Schedule starts a top-level part; anything else keeps the
    style level, because DOCX authors reuse one heading style and numbering is the better signal."""
    found = _starts_clause(text)
    if found:
        return found.group(1).count(".") + 1
    if _SUBCLAUSE.match(text):
        return len(path) if path and path[-1].lstrip().startswith("(") else len(path) + 1
    return 1 if _NAMED.match(text) else max(fallback, 1)


class DocxReader:
    """One pass over a document body; ask for `blocks` once."""

    def __init__(self, styles: dict[str, _Style], numbering: DocxNumbering, *, limit: int) -> None:
        self._styles, self._numbering = styles, numbering
        self._path: tuple[str, ...] = ()
        self._root = 0  # 1 once a Title is the breadcrumb root
        self._depth = 0  # table and text-box nesting
        self._remaining = limit  # output characters left for the whole document
        self.blocks: list[Block] = []
        # (relationship id, blocks before it, shown size in EMU) of each embedded picture.
        self.pictures: list[tuple[str, int, tuple[int, int] | None]] = []
        self._in_table: list[tuple[str, tuple[int, int] | None]] = []  # placed after the table

    def read(self, body: Element) -> list[Block]:
        self._body(body)
        return self.blocks

    def _chain(self, style_id: str | None) -> Iterator[_Style]:
        seen: set[str] = set()
        while style_id in self._styles and style_id not in seen and len(seen) < _STYLE_CHAIN_MAX:
            seen.add(style_id)
            style = self._styles[style_id]
            yield style
            style_id = style.based_on

    def _style_level(self, style_id: str | None) -> int | None:
        for style in self._chain(style_id):
            found = _HEADING.match(style.name.strip())
            if style.name.strip().lower() == "title":
                return 0
            if found:
                return int(found.group(1))
        found = _HEADING.match(style_id or "")  # a document without a styles part
        return 0 if style_id == "Title" else int(found.group(1)) if found else None

    def _text(self, paragraph: Element) -> tuple[str, bool]:
        """The paragraph's text with its list label, and whether it is a list item. A paragraph
        whose mark is a tracked deletion is gone in Word's final view: it takes no number and gives
        no text. A numbered paragraph left empty (its runs deleted, mark kept) still counts a
        number but gives no block (a bare label is not content)."""
        ppr = paragraph.find(W + "pPr")
        style_id = _val(ppr.find(W + "pStyle")) if ppr is not None else None
        text = paragraph_text(paragraph)
        if _deleted(ppr):
            return "", False
        chain = [ppr, *(s.ppr for s in self._chain(style_id))]
        numbered = resolve(chain, self._numbering, style_id)
        label = self._numbering.label(*numbered) if numbered else ""
        if label and text and not (text == label or text.startswith(label + " ")):
            text = f"{label} {text}"
        listed = numbered is not None or any(
            s.name.startswith("List") for s in self._chain(style_id)
        )
        return text, listed

    @contextmanager
    def _nested(self) -> Generator[None]:
        """One level deeper into a table or text box; too deep is a typed CORRUPT."""
        self._depth += 1
        try:
            if self._depth > _MAX_NESTING:
                raise IngestionError(FailureReason.CORRUPT, "docx_too_deep")
            yield
        finally:
            self._depth -= 1

    def _add(self, kind: BlockKind, text: str) -> None:
        self.blocks.append(Block(kind=kind, text=text, path=self._path))

    def _drawings(self, paragraph: Element) -> list[tuple[str, tuple[int, int] | None]]:
        """The paragraph's pictures; none for a paragraph Word's final view removes."""
        if _deleted(paragraph.find(W + "pPr")):
            return []
        return list(drawing_pictures(paragraph))

    def _place(self, found: list[tuple[str, tuple[int, int] | None]]) -> None:
        self.pictures += [(rid, len(self.blocks), extent) for rid, extent in found]

    def _body(self, container: Element) -> None:
        for element in _items(container, frozenset({_P, _TBL})):
            if element.tag == _TBL:
                self._table_blocks(element)
                continue
            text, listed = self._text(element)
            ppr = element.find(W + "pPr")
            level = self._style_level(_val(ppr.find(W + "pStyle")) if ppr is not None else None)
            if text and level is not None:
                self._heading(text, level)
            elif text:
                self._add(BlockKind.LIST_ITEM if listed else BlockKind.PARAGRAPH, text)
            self._place(self._drawings(element))
            for box in _text_boxes(element):
                with self._nested():
                    self._body(box)

    def _heading(self, text: str, level: int) -> None:
        if level == 0 and not self._root:
            self._path, self._root = (text,), 1
        else:
            depth = clause_level(text, level, self._path[self._root :])
            self._path = (*self._path[: self._root + depth - 1], text)
        self._add(BlockKind.HEADING, text)

    def _table_lines(self, table: Element) -> list[str]:
        headers, rows = self._table(table)
        lines = render_rows(headers, rows, limit=self._remaining)
        if not lines and any(headers):
            lines = [" | ".join(h for h in headers if h)]  # a header-only table is one row
        self._remaining -= sum(len(line) for line in lines)  # one budget for the whole document
        return lines

    def _table_blocks(self, table: Element) -> None:
        for line in self._table_lines(table):
            self._add(BlockKind.TABLE, line)
        self._place(self._in_table)
        self._in_table = []

    def _cell_text(self, cell: Element) -> str:
        parts: list[str] = []
        for element in _items(cell, frozenset({_P, _TBL})):
            if element.tag == _P:
                parts.append(self._text(element)[0])
                self._in_table += self._drawings(element)
                for box in _text_boxes(element):
                    with self._nested():
                        parts.append(self._cell_text(box))
            else:  # a nested table: its rows become text inside this cell
                parts.append(" / ".join(self._table_lines(element)))
        return " ".join(p for p in parts if p)

    def _table(self, table: Element) -> tuple[list[str], list[list[str]]]:
        """(header, body rows). A gridSpan repeats a cell across its columns and a vMerge
        continuation repeats the cell above. Header rows are rows marked tblHeader, or a merged
        group header and the sub-header row under it."""
        with self._nested():
            return self._grid(table)

    def _grid(self, table: Element) -> tuple[list[str], list[list[str]]]:
        rows: list[list[str]] = []
        marked: list[bool] = []
        above: dict[int, str] = {}
        merged = False
        for tr in _items(table, frozenset({_TR})):
            props = tr.find(W + "trPr")
            row = [""] * min(_span(props, "gridBefore", 0), _MAX_SPAN)
            for tc in _items(tr, frozenset({_TC})):
                cell_props = tc.find(W + "tcPr")
                span = min(max(_span(cell_props, "gridSpan", 1), 1), _MAX_SPAN)
                vmerge = cell_props.find(W + "vMerge") if cell_props is not None else None
                column = len(row)
                if vmerge is not None and vmerge.get(W + "val", "continue") == "continue":
                    text = above.get(column, "")
                    merged = merged or len(rows) == 1  # a header cell spanning two rows
                else:
                    text = self._cell_text(tc)
                merged = merged or (span > 1 and not rows)
                above.update({column + offset: text for offset in range(span)})
                row.extend([text] * span)
            if any(c.strip() for c in row):
                rows.append(row)
                marked.append(props is not None and props.find(W + "tblHeader") is not None)
        if not rows:
            return [], []
        head = max(subheader_rows(rows, merged), 1)
        while head < len(rows) - 1 and marked[head] and all(marked[:head]):
            head += 1
        return (stack_headers(rows[:head]) if head > 1 else rows[0]), rows[head:]
