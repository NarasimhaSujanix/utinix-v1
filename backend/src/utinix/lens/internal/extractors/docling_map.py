"""Docling document to Lens blocks.

A pure function over `docling_core` types: no I/O, no model, no Docling pipeline. The sandboxed
extractor (which runs Docling itself) wraps this; keeping the mapping separate means it is
unit-tested with hand-built documents instead of a real parse.

Heading levels come from the clause number when the text has one. Docling's own level is a
layout guess and is routinely flat for numbered circulars (every heading "level 1"), which
would give "3.2.1 Carry over" the same breadcrumb depth as "3 Leave". Unnumbered headings,
such as DOCX styles, keep Docling's level.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.text import TextItem
from docling_core.types.doc.labels import DocItemLabel

from utinix.lens.internal.extractors.text import render_row
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

# One level below the deepest numbered clause on the stack; see `clause_level`.
SUBCLAUSE = -1

_WHITESPACE = re.compile(r"\s+")
_NUMBERED = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\.?(?:\s|$)")
_ROMAN = r"(?=[ivxlc])c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
_NAMED = re.compile(
    rf"^(?:annexure|annex|appendix|schedule)[\s-]+(?:[a-z]|\d{{1,3}}|{_ROMAN})(?:$|[\s:.\-\u2013(])",
    re.IGNORECASE,
)
_SUBCLAUSE = re.compile(r"^\((?:[a-z]{1,2}|[ivxlc]{1,6})\)(?:\s|$)", re.IGNORECASE)

_PAGE_FURNITURE = frozenset({DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER})
_HEADING_LABELS = frozenset({DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER})


def _collapse(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def clause_level(text: str) -> int | None:
    """Heading level implied by a clause number, or None when the text has none.

    "3" is 1, "3.2" is 2, "3.2.1" is 3. Annexure, Annex, Appendix and Schedule are 1. A lettered
    or roman sub-clause such as "(a)" returns `SUBCLAUSE`: its level depends on the clause above
    it, which only the caller's stack knows.
    """
    stripped = text.strip()
    numbered = _NUMBERED.match(stripped)
    if numbered is not None:
        return numbered.group(1).count(".") + 1
    if _NAMED.match(stripped) is not None:
        return 1
    if _SUBCLAUSE.match(stripped) is not None:
        return SUBCLAUSE
    return None


@dataclass(slots=True)
class _Entry:
    level: int
    title: str
    subclause: bool


class _Breadcrumb:
    """The heading stack; a heading's own path includes itself, as in the text extractor."""

    def __init__(self) -> None:
        self._stack: list[_Entry] = []

    def push(self, title: str, level: int, *, subclause: bool) -> None:
        if subclause:
            clauses = [entry.level for entry in self._stack if not entry.subclause]
            level = (max(clauses) if clauses else 0) + 1
        while self._stack and self._stack[-1].level >= level:
            self._stack.pop()
        self._stack.append(_Entry(level=level, title=title, subclause=subclause))

    @property
    def path(self) -> tuple[str, ...]:
        return tuple(entry.title for entry in self._stack)


def _page(item: DocItem) -> int | None:
    return item.prov[0].page_no if item.prov else None


def _join_header(parts: Iterable[str]) -> str:
    """Join stacked header texts, dropping blanks and consecutive repeats (a rowspan'd cell)."""
    kept: list[str] = []
    for part in parts:
        if part and (not kept or kept[-1] != part):
            kept.append(part)
    return " / ".join(kept)


def _table_rows(item: TableItem) -> tuple[list[str], list[list[str]]]:
    """Split a table into joined header texts and body rows, each `num_cols` wide."""
    cols = item.data.num_cols
    grid: dict[int, list[str]] = {}
    header_rows: set[int] = set()
    for cell in item.data.table_cells:
        text = _collapse(cell.text)
        for r in range(
            cell.start_row_offset_idx, max(cell.end_row_offset_idx, cell.start_row_offset_idx + 1)
        ):
            row = grid.setdefault(r, [""] * cols)
            for c in range(cell.start_col_offset_idx, min(cell.end_col_offset_idx, cols)):
                row[c] = text
            if cell.column_header:
                header_rows.add(r)
    headers = [_join_header(grid[r][c] for r in sorted(header_rows)) for c in range(cols)]
    body = [grid[r] for r in sorted(grid) if r not in header_rows]
    return headers, body


def _text_kind(label: DocItemLabel) -> BlockKind:
    if label is DocItemLabel.LIST_ITEM:
        return BlockKind.LIST_ITEM
    if label is DocItemLabel.CAPTION:
        return BlockKind.CAPTION
    return BlockKind.PARAGRAPH


def _heading_level(label: DocItemLabel, docling_level: int, text: str) -> int:
    if label is DocItemLabel.TITLE:
        return 0
    return clause_level(text) or docling_level


def docling_to_parsed(doc: DoclingDocument, meta: DocumentMeta) -> ParsedDocument:
    """Map `doc` to Lens blocks in reading order, dropping page furniture and pictures.

    `meta.page_count` is taken from the document; page facts come from a separate step.
    """
    blocks: list[Block] = []
    crumbs = _Breadcrumb()
    last_headers: list[str] | None = None
    last_cols = 0

    for item, _depth in doc.iterate_items(included_content_layers={ContentLayer.BODY}):
        if isinstance(item, TableItem):
            headers, body = _table_rows(item)
            cols = item.data.num_cols
            if not any(headers) and last_headers is not None and cols == last_cols:
                headers = last_headers
            last_headers, last_cols = headers, cols
            for row in body:
                rendered = render_row(headers, row)
                if rendered:
                    blocks.append(
                        Block(BlockKind.TABLE, rendered, page=_page(item), path=crumbs.path)
                    )
            continue
        if not isinstance(item, TextItem) or item.label in _PAGE_FURNITURE:
            continue
        text = _collapse(item.text)
        if not text:
            continue
        last_headers = None
        if item.label in _HEADING_LABELS:
            level = _heading_level(item.label, getattr(item, "level", 1), text)
            crumbs.push(text, level, subclause=level == SUBCLAUSE)
            kind = BlockKind.HEADING
        else:
            kind = _text_kind(item.label)
        blocks.append(Block(kind, text, page=_page(item), path=crumbs.path))

    page_count = len(doc.pages) or None
    return ParsedDocument(meta=replace(meta, page_count=page_count), blocks=tuple(blocks))
