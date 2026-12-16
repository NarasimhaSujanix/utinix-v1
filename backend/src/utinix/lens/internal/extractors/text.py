"""Plain text, Markdown, HTML and XML.

Two things here are load-bearing beyond "strip the tags".

Decoding is defensive and explicit. A BOM is honoured, then UTF-8 strict, then cp1252 as the
last resort for Windows-authored files; bytes that satisfy none of those raise
`IngestionError(UNDECODABLE)`. What this never does is decode with `errors="ignore"` or
`errors="replace"`, which would turn a wrong guess into mojibake that parses cleanly, indexes
cleanly, and is only discovered when someone reads an answer quoting garbage.

Headings build a breadcrumb stack, so every body block knows the section it came from. That
breadcrumb is what makes a retrieved chunk citable without re-reading the source document.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_HTML_TYPES = frozenset({"text/html", "application/xml"})
_MARKDOWN_TYPES = frozenset({"text/markdown"})
_CLAIMED = frozenset({"text/plain", "text/markdown", "text/html", "application/xml"})

_BLOCK_TAGS = frozenset(
    {"p", "div", "li", "tr", "td", "th", "section", "article", "blockquote", "pre", "br"}
)
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_DROPPED_TAGS = frozenset({"script", "style"})

_MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_WHITESPACE = re.compile(r"\s+")

# (kind, text, heading level); level is 0 for anything that is not a heading.
type _Item = tuple[BlockKind, str, int]


def _collapse(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def decode(payload: bytes) -> str:
    """Decode `payload` to text, or raise `IngestionError(UNDECODABLE)`.

    Never lossy: a failure to decode is a typed failure the caller can quarantine, not a
    string full of replacement characters that looks like a successful parse.
    """
    if payload.startswith(b"\xef\xbb\xbf"):
        return payload[3:].decode("utf-8")
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return payload.decode("utf-16")
        except UnicodeDecodeError as error:
            raise IngestionError(FailureReason.UNDECODABLE, "utf16_bom_invalid") from error
    for encoding in ("utf-8", "cp1252"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise IngestionError(FailureReason.UNDECODABLE, "no_candidate_encoding")


class _HtmlCollector(HTMLParser):
    """Collects block-level text, dropping script and style contents entirely."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[_Item] = []
        self._buffer: list[str] = []
        self._skip_depth = 0
        self._kind = BlockKind.PARAGRAPH
        self._level = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in _DROPPED_TAGS:
            self._skip_depth += 1
            return
        if tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
            self._flush()
        if tag in _HEADING_TAGS:
            self._kind = BlockKind.HEADING
            self._level = int(tag[1])

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROPPED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if tag in _BLOCK_TAGS or tag in _HEADING_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._buffer.append(data)

    def close(self) -> None:
        super().close()
        self._flush()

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
    return [
        (BlockKind.PARAGRAPH, _collapse(chunk), 0)
        for chunk in re.split(r"\n\s*\n", text)
        if _collapse(chunk)
    ]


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

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        text = decode(payload)
        if meta.media_type in _HTML_TYPES:
            items = _html_items(text)
        elif meta.media_type in _MARKDOWN_TYPES:
            items = _markdown_items(text)
        else:
            items = _plain_items(text)
        return _assemble(items, meta)
