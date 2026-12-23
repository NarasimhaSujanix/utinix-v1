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
from collections.abc import Sequence
from html.parser import HTMLParser

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_HTML_TYPES = frozenset({"text/html", "application/xml"})
_MARKDOWN_TYPES = frozenset({"text/markdown"})
_CLAIMED = frozenset({"text/plain", "text/markdown", "text/html", "application/xml"})

_BLOCK_TAGS = frozenset({"p", "div", "li", "section", "article", "blockquote", "pre", "br"})
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_DROPPED_TAGS = frozenset({"script", "style"})
_CELL_TAGS = frozenset({"td", "th"})

# Shared with the tabular extractor, which imports it from here: text is the lower module.
DEFAULT_MAX_BYTES = 64 * 1024 * 1024

_UTF8_BOM = b"\xef\xbb\xbf"

_MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_WHITESPACE = re.compile(r"\s+")

# (kind, text, heading level); level is 0 for anything that is not a heading.
type _Item = tuple[BlockKind, str, int]


def _collapse(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def render_row(headers: Sequence[str], row: Sequence[str]) -> str:
    """Render one table row as `header: value` pairs, skipping blanks.

    Shared with the tabular extractor so an HTML table and a CSV of the same data produce
    comparable chunks: "4.5" means nothing without "rate", whichever format it arrived in.

    A blank cell is omitted rather than rendered as `header: `, so an empty column does not
    become noise in every chunk derived from the table. Blank cells still occupy their index,
    so a value is never published under a neighbour's column name.
    """
    pairs: list[str] = []
    for index, cell in enumerate(row):
        value = cell.strip()
        if not value:
            continue
        header = headers[index].strip() if index < len(headers) else f"column_{index + 1}"
        pairs.append(f"{header or f'column_{index + 1}'}: {value}")
    return " | ".join(pairs)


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


class _HtmlCollector(HTMLParser):
    """Collects block-level text, dropping script and style contents entirely.

    A `<tr>` becomes one `BlockKind.TABLE` block, not one block per cell. Only TABLE blocks
    are kept whole by the chunker; cells emitted as loose paragraphs are packed into whatever
    prose surrounds them, which is how "4.50" ends up adrift from "rate". Nested tables are
    not modelled: the inner rows are emitted and the enclosing cell's own text is dropped.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[_Item] = []
        self._buffer: list[str] = []
        self._skip_depth = 0
        self._kind = BlockKind.PARAGRAPH
        self._level = 0
        self._headers: list[str] = []
        self._cells: list[str] | None = None
        self._in_cell = False
        self._row_is_header = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in _DROPPED_TAGS:
            # Flushed on entry, not just on exit: otherwise the text before the dropped
            # element and the text after it concatenate with no separator. Within a cell,
            # separate instead: flushing would scatter part of the row into prose again.
            if self._in_cell:
                self._separate()
            else:
                self._flush()
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "table":
            self._end_row()
            self._flush()
            self._headers = []
        elif tag == "tr":
            self._flush()
            self._cells = []
            self._in_cell = False
            self._row_is_header = True
        elif tag in _CELL_TAGS:
            self._start_cell(header=tag == "th")
        elif self._cells is not None:
            if tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
                self._separate()
        elif tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
            self._flush()
            if tag in _HEADING_TAGS:
                self._kind = BlockKind.HEADING
                self._level = int(tag[1])

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROPPED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag in _CELL_TAGS:
            self._take_cell()
        elif tag == "tr":
            self._end_row()
        elif tag == "table":
            self._end_row()
            self._headers = []
        elif self._cells is not None:
            if tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
                self._separate()
        elif tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._buffer.append(data)

    def close(self) -> None:
        super().close()
        self._end_row()
        self._flush()

    def _separate(self) -> None:
        """Separate block markup or dropped content without ending the cell.

        Inline markup must not add spaces: `4.<b>50</b>` is still the value `4.50`.
        """
        if self._in_cell:
            self._buffer.append(" ")

    def _start_cell(self, *, header: bool) -> None:
        if self._cells is None:
            self._cells = []
            self._row_is_header = True
        if self._in_cell:
            self._take_cell()
        else:
            # Whitespace and stray text between cells belong to no column.
            self._buffer.clear()
        self._in_cell = True
        # A row header (<th> beside <td>) labels data, not the table's columns.
        # Only an all-th row may be consumed as column headers.
        self._row_is_header = self._row_is_header and header

    def _take_cell(self) -> None:
        text = _collapse("".join(self._buffer))
        self._buffer.clear()
        if self._cells is None or not self._in_cell:
            return
        # Appended even when blank, so every value keeps the index of its own column.
        self._cells.append(text)
        self._in_cell = False

    def _end_row(self) -> None:
        if self._cells is None:
            return
        self._take_cell()
        cells = self._cells
        self._cells = None
        self._in_cell = False
        self._buffer.clear()
        if self._row_is_header and not self._headers:
            # The header row names the columns instead of becoming a block of its own,
            # exactly as the first line of a CSV does.
            self._headers = cells
            return
        rendered = render_row(self._headers, cells)
        if rendered:
            self.items.append((BlockKind.TABLE, rendered, 0))

    def _flush(self) -> None:
        text = _collapse("".join(self._buffer))
        self._buffer.clear()
        if text:
            self.items.append((self._kind, text, self._level))
        self._kind = BlockKind.PARAGRAPH
        self._level = 0


def _html_items(text: str) -> list[_Item]:
    collector = _HtmlCollector()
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
