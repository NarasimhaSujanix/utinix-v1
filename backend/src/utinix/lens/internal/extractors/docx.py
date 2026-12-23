"""DOCX text extraction for chat-attached documents (ADR 0023).

Covers modern Office XML (``.docx``) only; legacy ``.doc`` (Word 97-2003 binary) is out of
scope. The ZIP contains ``word/document.xml``; we walk its body with the stdlib XML parser
(no new dependency). Headings become ``HEADING`` blocks that drive the chunker's
breadcrumbs, paragraphs become ``PARAGRAPH`` blocks, each table row becomes one ``TABLE``
block rendered as ``header: value`` pairs (shared with the text extractor's HTML tables so a
retrieved row stays meaningful on its own).

Load-bearing details:

- Size cap on the expanded ``word/document.xml``. A ZIP bomb could present as a few-KB docx
  whose inner XML explodes to many GB; we read with a bounded limit and quarantine beyond it
  rather than letting the parser allocate unboundedly.
- No metadata (``docProps/core.xml``) is read into ``DocumentMeta.title``: the author's own
  Title field routinely carries a path or a person's name (I-1). The caller-supplied
  (masked) filename stays as the title.
- Hyperlinks and inline images lose their URLs and binary payloads: only text runs reach
  the output. A link's text content is kept.
"""

from __future__ import annotations

import zipfile
from collections.abc import Iterable
from io import BytesIO
from xml.etree.ElementTree import Element, ParseError

from defusedxml.ElementTree import fromstring as _parse_xml  # safe against entity bombs

from utinix.lens.internal.extractors.text import render_row
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"})

# Namespace prefix used throughout WordprocessingML.
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# Element tag names, with the namespace prefix baked in once.
_BODY, _P, _R, _T, _TAB, _BR = _W + "body", _W + "p", _W + "r", _W + "t", _W + "tab", _W + "br"
_PPR, _PSTYLE, _VAL = _W + "pPr", _W + "pStyle", _W + "val"
_TBL, _TR, _TC = _W + "tbl", _W + "tr", _W + "tc"
_NUMPR, _NUMID = _W + "numPr", _W + "numId"

# How big the inner XML is allowed to grow after inflation. 32 MiB is well above a realistic
# attachment (the port's cap is 20 MiB of ZIP), and well below the hundreds of MB a ZIP bomb
# needs to be dangerous.
MAX_DOCUMENT_XML_BYTES = 32 * 1024 * 1024


def _paragraph_style(paragraph: Element) -> str | None:
    """The style name on a paragraph (e.g. ``Heading1``, ``Title``), or ``None``."""
    pstyle = paragraph.find(_PPR + "/" + _PSTYLE)
    return None if pstyle is None else pstyle.get(_VAL)


def _heading_level(style: str | None) -> int | None:
    """``Heading1``..``Heading9`` → 1..9; ``Title`` → 1; otherwise ``None``."""
    if style is None:
        return None
    if style == "Title":
        return 1
    if style.startswith("Heading") and style[7:].isdigit():
        level = int(style[7:])
        return level if 1 <= level <= 9 else None
    return None


def _paragraph_text(paragraph: Element) -> str:
    """Concatenate all text runs inside a paragraph. Tabs become spaces, breaks are spaces
    too; the chunker normalises whitespace further."""
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == _T and node.text:
            parts.append(node.text)
        elif node.tag in {_TAB, _BR}:
            parts.append(" ")
    return "".join(parts).strip()


def _is_list_item(paragraph: Element) -> bool:
    numpr = paragraph.find(_PPR + "/" + _NUMPR)
    return numpr is not None and numpr.find(_NUMID) is not None


def _cells(row: Element) -> list[str]:
    return [" ".join(_paragraph_text(p) for p in cell.findall(_P)).strip()
            for cell in row.findall(_TC)]  # fmt: skip


def _blocks_from_body(body: Element) -> Iterable[Block]:
    """Walk the body's direct children, emitting a block per paragraph and per table row."""
    for child in body:
        if child.tag == _P:
            text = _paragraph_text(child)
            if not text:
                continue
            style = _paragraph_style(child)
            level = _heading_level(style)
            if level is not None:
                yield Block(kind=BlockKind.HEADING, text=text)
            elif _is_list_item(child):
                yield Block(kind=BlockKind.LIST_ITEM, text=text)
            else:
                yield Block(kind=BlockKind.PARAGRAPH, text=text)
        elif child.tag == _TBL:
            rows = child.findall(_TR)
            if not rows:
                continue
            headers = _cells(rows[0])
            # The first row names the columns, so it is not emitted as a block of its own;
            # if the table has only one row, treat that row as the data too so a single-row
            # table is not silently lost.
            data_rows = rows[1:] if len(rows) > 1 else rows
            for row in data_rows:
                rendered = render_row(headers, _cells(row))
                if rendered:
                    yield Block(kind=BlockKind.TABLE, text=rendered)


def _attach_breadcrumbs(blocks: Iterable[Block]) -> list[Block]:
    """Build a breadcrumb path for each block from the enclosing headings (same rule as the
    text extractor)."""
    stack: list[tuple[int, str]] = []
    out: list[Block] = []
    for block in blocks:
        if block.kind is BlockKind.HEADING:
            # Level inference: the DOCX heading level is not carried on the Block (only kind
            # and text are). Use a single-level stack on PARAGRAPH blocks, which keeps the
            # breadcrumb short and predictable. Nested heading support lands when the
            # chunker needs more than the top-most heading.
            stack = [(1, block.text)]
        out.append(Block(kind=block.kind, text=block.text,
                         path=tuple(t for _, t in stack)))  # fmt: skip
    return out


class DocxExtractor:
    """Handles ``application/vnd.openxmlformats-officedocument.wordprocessingml.document``."""

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        try:
            with zipfile.ZipFile(BytesIO(payload)) as zf:
                info = zf.getinfo("word/document.xml")
                if info.file_size > MAX_DOCUMENT_XML_BYTES:
                    raise IngestionError(FailureReason.TOO_LARGE, "docx_xml_cap_exceeded")
                xml_bytes = zf.read("word/document.xml")
        except KeyError as error:
            raise IngestionError(FailureReason.CORRUPT, "docx_missing_body") from error
        except zipfile.BadZipFile as error:
            raise IngestionError(FailureReason.CORRUPT, "docx_bad_zip") from error
        try:
            root = _parse_xml(xml_bytes)
        except ParseError as error:
            raise IngestionError(FailureReason.CORRUPT, "docx_bad_xml") from error

        body = root.find(_BODY)
        if body is None:
            raise IngestionError(FailureReason.CORRUPT, "docx_missing_body")

        blocks = _attach_breadcrumbs(_blocks_from_body(body))
        if not blocks:
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_paragraphs")
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
