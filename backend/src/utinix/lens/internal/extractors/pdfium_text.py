"""PDF text layer through PDFium: paragraphs per page, plus per-page facts.

This reads the text layer only. PDFium reports a page's text as lines (one rect each); lines
that sit close below one another join into a paragraph, so a citation names a readable unit and
not one physical line. Page facts come from `pdf_facts`, so `check_text_layer` can tell a
scanned page from a text page whichever extractor produced the text.

Payloads are untrusted. Every PDFium handle is closed deterministically, every failure is an
`IngestionError` whose message never carries the document or PDFium's own text (invariant I-1),
and nothing from the file's metadata reaches `DocumentMeta.title`.
"""

# pypdfium2 ships no usable type information, so pyright strict cannot see through its API.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

from dataclasses import replace
from typing import Final

import pypdfium2 as pdfium

from utinix.lens.internal.extractors.pdf_facts import pdf_page_facts
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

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


def _union(boxes: list[_Rect]) -> _Rect | None:
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _lines(page: pdfium.PdfPage) -> list[tuple[str, _Rect]]:
    """The page's text lines in reading order, each with the union of its character boxes.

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
        lines: list[tuple[str, _Rect]] = []
        boxes: list[_Rect] = []
        current: list[str] = []

        def flush() -> None:
            line = "".join(current)
            current.clear()
            union = _union(boxes)
            boxes.clear()
            if line.strip():
                lines.append((line, union if union is not None else page.get_bbox()))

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
                    boxes.append((left, bottom, right, top))
        flush()
        return lines
    finally:
        textpage.close()


def group_lines(lines: list[tuple[str, _Rect]]) -> list[str]:
    """Group lines into paragraphs. A wrapped line joins with a newline so that normalisation
    can repair hyphenation; a second run on the same line joins with a space."""
    groups: list[tuple[list[str], _Rect]] = []
    for text, rect in lines:
        if groups:
            texts, prev = groups[-1]
            height = max(prev[3] - prev[1], 1.0)
            if abs(rect[3] - prev[3]) < height * _SAME_LINE:
                texts[-1] = f"{texts[-1]} {text}"
                groups[-1] = (texts, rect)
                continue
            if -height * _MAX_OVERLAP <= prev[1] - rect[3] <= height * _MAX_GAP:
                texts.append(text)
                groups[-1] = (texts, rect)
                continue
        groups.append(([text], rect))
    return ["\n".join(t.strip("\r\n") for t in texts) for texts, _ in groups]


class PdfiumTextExtractor:
    """Handles ``application/pdf`` via PDFium's text layer. No OCR."""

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
                    blocks.extend(
                        Block(BlockKind.PARAGRAPH, text, index + 1)
                        for text in group_lines(_lines(page))
                    )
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
