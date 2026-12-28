"""Plain text, Markdown, HTML and XML.

Two things here are load-bearing beyond "strip the tags".

Decoding is defensive and explicit. A BOM is honoured, then UTF-8 strict, then cp1252 as the
last resort for Windows-authored files; bytes that satisfy none of those raise
`IngestionError(UNDECODABLE)`. What this never does is decode with `errors="ignore"` or
`errors="replace"`, which would turn a wrong guess into mojibake that parses cleanly, indexes
cleanly, and is only discovered when someone reads an answer quoting garbage.

Headings build a breadcrumb stack, so every body block knows the section it came from. That
breadcrumb is what makes a retrieved chunk citable without re-reading the source document.

HTML tables stay tables. A `<tr>` becomes one `BlockKind.TABLE` block rendered as
`header: value` pairs, the same shape the tabular extractor produces, because a cell emitted
as its own paragraph is packed into the surrounding prose by the chunker and a rate loses the
row it belonged to. HTML circulars are a primary source for this corpus.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from utinix.lens.internal.extractors.rows import (
    MAX_HEADER_ROWS,
    output_limit,
    render_rows,
    stack_headers,
)
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_HTML_TYPES = frozenset({"text/html", "application/xml"})
_MARKDOWN_TYPES = frozenset({"text/markdown"})
# `application/xml` is not claimed: the XML extractor owns it and hands malformed XML and XHTML
# back to this parser itself. Claimed twice, the registry would fall through to this parser
# when XML is refused, and a refused entity declaration would be indexed anyway.
_CLAIMED = frozenset({"text/plain", "text/markdown", "text/html"})

_BLOCK_TAGS = frozenset({"p", "div", "li", "section", "article", "blockquote", "pre", "br"})
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_DROPPED_TAGS = frozenset({"script", "style"})
_CELL_TAGS = frozenset({"td", "th"})

_MAX_TABLE_CELLS = 200_000  # expanded cells in one HTML table, spans included
_MAX_ROW_CELLS = 512
_MAX_TABLE_DEPTH = 32  # nested tables; each level re-renders its inner text
_MAX_SPAN = 50  # colspan cap; a rowspan may run 20x as far

# Shared with the tabular extractor, which imports it from here: text is the lower module.
DEFAULT_MAX_BYTES = 64 * 1024 * 1024

_UTF8_BOM = b"\xef\xbb\xbf"

_MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_WHITESPACE = re.compile(r"\s+")

# (kind, text, heading level); level is 0 for anything that is not a heading.
type _Item = tuple[BlockKind, str, int]


def _collapse(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _decode_ladder(payload: bytes) -> str:
    """UTF-8 strict, then cp1252, then a typed failure. Never lossy."""
    for encoding in ("utf-8", "cp1252"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise IngestionError(FailureReason.UNDECODABLE, "no_candidate_encoding")


def decode(payload: bytes) -> str:
    """Decode `payload` to text, or raise `IngestionError(UNDECODABLE)`.

    Never lossy: a failure to decode is a typed failure the caller can quarantine, not a
    string full of replacement characters that looks like a successful parse.
    """
    if payload.startswith(_UTF8_BOM):
        # A UTF-8 BOM followed by bytes that are not UTF-8 falls through to the ladder rather
        # than raising UNDECODABLE outright. The BOM states the author's intent, not a fact
        # about the bytes: Windows editors routinely write it ahead of a cp1252 body, and such
        # a file is fully recoverable. The fallback is still strict, so a genuinely undecodable
        # body reaches the ladder's typed failure instead of becoming mojibake - and a raw
        # UnicodeDecodeError can no longer escape past the orchestrator, which catches only
        # IngestionError and would otherwise lose the job unpersisted and unaudited.
        return _decode_ladder(payload[len(_UTF8_BOM) :])
    # The 4-byte UTF-32 BOMs are tested first: b"\xff\xfe\x00\x00" is UTF-32LE and also
    # prefixes the 2-byte UTF-16LE BOM, so checking UTF-16 first silently decodes a UTF-32
    # file as UTF-16 and yields text riddled with NULs. Decoded properly rather than refused,
    # because a BOM-marked UTF-32 file is unambiguous and the stdlib reads it exactly;
    # quarantining a file we can read without guessing would lose a document for nothing.
    if payload.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        try:
            return payload.decode("utf-32")
        except UnicodeDecodeError as error:
            raise IngestionError(FailureReason.UNDECODABLE, "utf32_bom_invalid") from error
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return payload.decode("utf-16")
        except UnicodeDecodeError as error:
            raise IngestionError(FailureReason.UNDECODABLE, "utf16_bom_invalid") from error
    return _decode_ladder(payload)


@dataclass
class _HtmlTable:
    """One `<table>` being read: its rows with spans already expanded into plain cells.

    A cell with `colspan` repeats its value across the columns it covers, and one with
    `rowspan` repeats down the rows below it (`carry`), so every value stays under the headers
    of every column it spans. Both are counted as they grow: a few spanning cells must never
    expand into millions of copies, and a crafted page does exactly that.
    """

    budget: int
    rows: list[list[str]] = field(default_factory=list[list[str]])
    kinds: list[set[str]] = field(default_factory=list[set[str]])  # per row: th, td, thead
    cell: list[str] | None = None
    cell_span: int = 1
    cell_rows: int = 1
    row_done: bool = True
    section: str = ""  # thead, tbody or tfoot while inside one
    caption: list[str] | None = None  # open while inside <caption>
    captions: list[str] = field(default_factory=list[str])
    stray: list[str] = field(default_factory=list[str])  # text outside every cell
    cells: int = 0
    chars: int = 0
    # column -> (value, rows still to fill)
    carry: dict[int, tuple[str, int]] = field(default_factory=dict[int, tuple[str, int]])

    def new_row(self) -> None:
        self.rows.append([])
        self.kinds.append({"thead"} if self.section == "thead" else set())
        self.row_done = False

    def grow(self, row: list[str], values: list[str]) -> None:
        row.extend(values)
        self.cells += len(values)
        self.chars += sum(len(value) for value in values)
        if len(row) > _MAX_ROW_CELLS or self.cells > _MAX_TABLE_CELLS or self.chars > self.budget:
            raise IngestionError(FailureReason.TOO_LARGE, "html_table_expansion")

    def take_carry(self, row: list[str]) -> None:
        """Cells spanning down from rows above come first in this row."""
        while len(row) in self.carry:
            text, left = self.carry.pop(len(row))
            self.grow(row, [text])
            if left > 1:
                self.carry[len(row) - 1] = (text, left - 1)

    def end_row(self) -> None:
        if self.row_done or not self.rows:
            return
        row = self.rows[-1]
        while any(col >= len(row) for col in self.carry):
            if len(row) in self.carry:
                self.take_carry(row)
            else:
                self.grow(row, [""])
        self.row_done = True

    def end_cell(self) -> None:
        if self.cell is None:
            return
        text = _collapse("".join(self.cell))
        row = self.rows[-1]
        self.take_carry(row)
        start = len(row)
        self.grow(row, [text] * self.cell_span)
        if self.cell_rows > 1:
            for col in range(start, start + self.cell_span):
                self.carry[col] = (text, self.cell_rows - 1)
        # Reset so a span never leaks onto the next cell.
        self.cell, self.cell_span, self.cell_rows = None, 1, 1


def _header_row(kinds: set[str]) -> bool:
    """A header row is inside `<thead>` or all `<th>`: a `<th>` beside a `<td>` labels data."""
    return "thead" in kinds or ("th" in kinds and "td" not in kinds)


def _span(attrs: list[tuple[str, str | None]], name: str, cap: int, zero: int = 1) -> int:
    """`colspan`/`rowspan`, capped. `rowspan="0"` means "to the end of the table section"."""
    raw = (next((value for key, value in attrs if key == name), None) or "1").strip()
    if not raw.isdigit():
        return 1
    value = int(raw)
    return min(value, cap) if value > 0 else zero


class _HtmlCollector(HTMLParser):
    """Collects block-level text, dropping script and style contents entirely.

    A table row becomes one `BlockKind.TABLE` block, not one block per cell. Only TABLE blocks
    are kept whole by the chunker; cells emitted as loose paragraphs are packed into whatever
    prose surrounds them, which is how "4.50" ends up adrift from "rate". Row and column spans
    are expanded, consecutive header rows are stacked (`group > band`), a caption is a
    CAPTION block and text stray between rows a paragraph, both ahead of the table. A nested
    table is flattened into the cell that contains it.

    `budget` is how many characters the whole page may render: spans and repeated headers
    multiply text, so output is capped relative to the input.
    """

    def __init__(self, budget: int) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[_Item] = []
        self._buffer: list[str] = []
        self._skip_depth = 0
        self._kind = BlockKind.PARAGRAPH
        self._level = 0
        self._tables: list[_HtmlTable] = []
        self._left = budget

    def _emit(self, kind: BlockKind, text: str, level: int = 0) -> None:
        self._left -= len(text)
        if self._left < 0:
            raise IngestionError(FailureReason.TOO_LARGE, "html_output_too_large")
        self.items.append((kind, text, level))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _DROPPED_TAGS:
            # Flushed on entry, not just on exit: otherwise the text before the dropped
            # element and the text after it concatenate with no separator. Within a cell,
            # separate instead: flushing would scatter part of the row into prose again.
            if self._tables:
                self._separate()
            else:
                self._flush()
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if self._tables:
            self._table_start(tag, attrs)
        elif tag == "table":
            self._flush()
            self._tables.append(_HtmlTable(self._left))
        elif tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
            self._flush()
            if tag in _HEADING_TAGS:
                self._kind = BlockKind.HEADING
                self._level = int(tag[1])

    def _table_start(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        table = self._tables[-1]
        if tag == "table":
            if len(self._tables) >= _MAX_TABLE_DEPTH:
                raise IngestionError(FailureReason.TOO_LARGE, "html_tables_too_deep")
            self._tables.append(_HtmlTable(self._left))
        elif tag in ("thead", "tbody", "tfoot"):
            table.end_cell()
            table.end_row()
            table.carry.clear()  # a rowspan never crosses a table section
            table.section = tag
        elif tag == "caption":
            table.caption = []
        elif tag == "tr":
            table.end_cell()
            table.end_row()
            table.new_row()
        elif tag in _CELL_TAGS:
            table.end_cell()
            if not table.rows or table.row_done:
                table.new_row()
            table.kinds[-1].add(tag)
            table.cell = []
            table.cell_span = _span(attrs, "colspan", _MAX_SPAN)
            table.cell_rows = _span(attrs, "rowspan", _MAX_SPAN * 20, zero=_MAX_SPAN * 20)
        elif tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
            self._separate()

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROPPED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if self._tables:
            table = self._tables[-1]
            if tag in _CELL_TAGS:
                table.end_cell()
            elif tag in ("tr", "thead", "tbody", "tfoot"):
                table.end_cell()
                table.end_row()
                if tag != "tr":
                    table.carry.clear()
                    table.section = ""
            elif tag == "caption" and table.caption is not None:
                table.captions.append(_collapse("".join(table.caption)))
                table.caption = None
            elif tag == "table":
                self._close_table()
            elif tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
                self._separate()
        elif tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if not self._tables:
            self._buffer.append(data)
            return
        table = self._tables[-1]
        if table.cell is not None:
            table.cell.append(data)
        elif table.caption is not None:
            table.caption.append(data)
        elif data.strip():
            table.stray.append(data)

    def close(self) -> None:
        super().close()
        while self._tables:
            self._close_table()
        self._flush()

    def _separate(self) -> None:
        """Separate block markup or dropped content inside a cell without ending the cell.

        Inline markup must not add spaces: `4.<b>50</b>` is still the value `4.50`.
        """
        if self._tables and self._tables[-1].cell is not None:
            self._tables[-1].cell.append(" ")

    def _close_table(self) -> None:
        table = self._tables.pop()
        table.end_cell()
        table.end_row()
        before = [text for text in (*table.captions, _collapse(" ".join(table.stray))) if text]
        kept = [
            (row, kinds) for row, kinds in zip(table.rows, table.kinds, strict=True) if any(row)
        ]
        rows = [row for row, _ in kept]
        head = 0
        if kept and _header_row(kept[0][1]):
            head = 1
            while head < min(len(kept) - 1, MAX_HEADER_ROWS) and _header_row(kept[head][1]):
                head += 1
        headers = stack_headers(rows[:head]) if head > 1 else (rows[0] if head else [])
        try:
            lines = render_rows(headers, rows[head:], limit=max(self._left, 0))
        except IngestionError as error:
            raise IngestionError(FailureReason.TOO_LARGE, "html_output_too_large") from error
        if self._tables:
            # Nested: the inner table becomes text inside the cell that contains it.
            outer = self._tables[-1]
            if outer.cell is None:
                if not outer.rows or outer.row_done:
                    outer.new_row()
                outer.cell, outer.cell_span, outer.cell_rows = [], 1, 1
            outer.cell.append(" " + " / ".join([*before, *lines]) + " ")
            return
        self._flush()
        for number, text in enumerate(before):
            kind = BlockKind.CAPTION if number < len(table.captions) else BlockKind.PARAGRAPH
            self._emit(kind, text)
        for line in lines:
            self._emit(BlockKind.TABLE, line)

    def _flush(self) -> None:
        text = _collapse("".join(self._buffer))
        self._buffer.clear()
        if text:
            self._emit(self._kind, text, self._level)
        self._kind = BlockKind.PARAGRAPH
        self._level = 0


def _html_items(text: str) -> list[_Item]:
    collector = _HtmlCollector(output_limit(len(text)))
    collector.feed(text)
    collector.close()
    return collector.items


def _markdown_items(text: str) -> list[_Item]:
    items: list[_Item] = []
    paragraph: list[str] = []

    def flush() -> None:
        joined = _collapse(" ".join(paragraph))
        paragraph.clear()
        if joined:
            items.append((BlockKind.PARAGRAPH, joined, 0))

    for line in text.splitlines():
        heading = _MARKDOWN_HEADING.match(line.strip())
        if heading is not None:
            flush()
            title = _collapse(heading.group(2))
            if title:
                items.append((BlockKind.HEADING, title, len(heading.group(1))))
        elif line.strip():
            paragraph.append(line)
        else:
            flush()
    flush()
    return items


def _plain_items(text: str) -> list[_Item]:
    """Paragraphs split at blank lines. Line breaks inside one are kept, because a numbered
    clause that starts a line is what the structure stage reads."""
    items: list[_Item] = []
    for chunk in re.split(r"\n\s*\n", text):
        lines = [collapsed for line in chunk.splitlines() if (collapsed := _collapse(line))]
        if lines:
            items.append((BlockKind.PARAGRAPH, "\n".join(lines), 0))
    return items


def _assemble(items: list[_Item], meta: DocumentMeta) -> ParsedDocument:
    """Turn flat items into blocks, giving each the breadcrumb of its enclosing headings."""
    stack: list[tuple[int, str]] = []
    blocks: list[Block] = []
    for kind, text, level in items:
        if kind is BlockKind.HEADING:
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, text))
        blocks.append(Block(kind=kind, text=text, path=tuple(title for _, title in stack)))
    return ParsedDocument(meta=meta, blocks=tuple(blocks))


class TextExtractor:
    """Handles the text family: plain, Markdown, HTML and XML."""

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def __init__(self, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self._max_bytes = max_bytes

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        # Before `decode`, which would materialise the whole file as a str (same bound as the
        # tabular extractor).
        if len(payload) > self._max_bytes:
            raise IngestionError(FailureReason.TOO_LARGE, "byte_cap_exceeded")
        text = decode(payload)
        if meta.media_type in _HTML_TYPES:
            items = _html_items(text)
        elif meta.media_type in _MARKDOWN_TYPES:
            items = _markdown_items(text)
        else:
            items = _plain_items(text)
        return _assemble(items, meta)
