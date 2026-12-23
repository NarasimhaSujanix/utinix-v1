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

_Rect = tuple[float, float, float, float]  # left, bottom, right, top in page space


def _lines(page: pdfium.PdfPage) -> list[tuple[str, _Rect]]:
    """The page's text lines in reading order, each with its rect."""
    textpage = page.get_textpage()
    try:
        lines: list[tuple[str, _Rect]] = []
        for index in range(textpage.count_rects()):
            rect = textpage.get_rect(index)
            text = textpage.get_text_bounded(*rect)
            if text.strip():
                lines.append((text, rect))
        if not lines:
            # No rects but text anyway (a degenerate page box): keep it as one line.
            text = textpage.get_text_range()
            if text.strip():
                lines.append((text, page.get_bbox()))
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
