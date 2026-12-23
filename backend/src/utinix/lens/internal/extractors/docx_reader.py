"""The body of a DOCX as Lens blocks, read the way Word shows it (KN-06).

Built on the stdlib ElementTree trees that `DocxExtractor` parses with defusedxml, so this module
never parses untrusted XML itself and every walk is iterative or depth-capped (a crafted nesting
cannot exhaust the stack). Beyond plain paragraphs it keeps what Word shows and a naive reader
drops: content controls, tracked insertions (deleted text and field codes are left out), text
boxes (read after their anchor paragraph), nested tables (flattened into their cell), merged
table cells and two-row headers, and Word's automatic numbering ("3.2.1", "(a)", "Annexure A"),
which is the clause citation. The numbers reach both the block text and the breadcrumbs.

Header and footer parts are not in the body and are never read: running page furniture would
repeat in every chunk. Nothing here logs: text is document content (I-1).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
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

# Subtrees whose text is not the paragraph's: deleted and moved-away text, field codes, text
# boxes (their own paragraphs), the Fallback copy of an AlternateContent and properties.
_NOT_TEXT = frozenset(
    W + name for name in ("del", "moveFrom", "delText", "instrText", "txbxContent", "pPr", "rPr")
) | {_MC + "Fallback", W + "fldData"}
_WRAPPERS = frozenset(W + name for name in ("sdt", "sdtContent", "customXml", "smartTag"))
_P, _TBL, _TR, _TC = W + "p", W + "tbl", W + "tr", W + "tc"
_MAX_SPAN = 64  # a crafted gridSpan cannot make a row millions of cells wide
_MAX_TABLE_DEPTH = 16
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


def _span(props: Element | None, name: str, default: int) -> int:
    raw = _val(props.find(W + name)) if props is not None else None
    return int(raw) if raw is not None and raw.isdigit() else default


def _starts_clause(text: str) -> re.Match[str] | None:
    found = _NUMBERED.match(text)
    return None if found and _QUANTITY.match(text, found.end()) else found  # "11 kV" is no clause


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
        self._styles, self._numbering, self._limit = styles, numbering, limit
        self._path: tuple[str, ...] = ()
        self._root = 0  # 1 once a Title is the breadcrumb root
        self._depth = 0
        self.blocks: list[Block] = []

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
        """The paragraph's text with its list label, and whether it is a list item. The label
        is taken before the empty check because Word counts an empty numbered paragraph."""
        ppr = paragraph.find(W + "pPr")
        style_id = _val(ppr.find(W + "pStyle")) if ppr is not None else None
        chain = [ppr, *(s.ppr for s in self._chain(style_id))]
        numbered = resolve(chain, self._numbering, style_id)
        label = self._numbering.label(*numbered) if numbered else ""
        text = paragraph_text(paragraph)
        if label and not text.startswith(label):
            text = f"{label} {text}".strip()
        listed = numbered is not None or any(
            s.name.startswith("List") for s in self._chain(style_id)
        )
        return text, listed

    def _add(self, kind: BlockKind, text: str) -> None:
        self.blocks.append(Block(kind=kind, text=text, path=self._path))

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
            for box in _text_boxes(element):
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
        lines = render_rows(headers, rows, limit=self._limit)
        if not lines and any(headers):
            lines = [" | ".join(h for h in headers if h)]  # a header-only table is one row
        return lines

    def _table_blocks(self, table: Element) -> None:
        for line in self._table_lines(table):
            self._add(BlockKind.TABLE, line)

    def _cell_text(self, cell: Element) -> str:
        parts: list[str] = []
        for element in _items(cell, frozenset({_P, _TBL})):
            if element.tag == _P:
                parts.append(self._text(element)[0])
                parts.extend(self._cell_text(box) for box in _text_boxes(element))
            else:  # a nested table: its rows become text inside this cell
                parts.append(" / ".join(self._table_lines(element)))
        return " ".join(p for p in parts if p)

    def _table(self, table: Element) -> tuple[list[str], list[list[str]]]:
        """(header, body rows). A gridSpan repeats a cell across its columns and a vMerge
        continuation repeats the cell above. Header rows are rows marked tblHeader, or a merged
        group header and the sub-header row under it."""
        self._depth += 1
        if self._depth > _MAX_TABLE_DEPTH:
            raise IngestionError(FailureReason.CORRUPT, "docx_too_deep")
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
        self._depth -= 1
        if not rows:
            return [], []
        head = max(subheader_rows(rows, merged), 1)
        while head < len(rows) - 1 and marked[head] and all(marked[:head]):
            head += 1
        return (stack_headers(rows[:head]) if head > 1 else rows[0]), rows[head:]
