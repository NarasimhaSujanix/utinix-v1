"""Page quality check: tells a scanned or garbled page from a page with a real text layer.

It is pure and works on `ParsedDocument.pages`, so it gates every paged document whichever
extractor produced it. A document where no page has usable text is an empty document (nothing
to index until OCR ships); one where only some pages are scanned is a failed extraction, so
the document is never indexed with silent holes in it.
"""

from __future__ import annotations

import unicodedata
from typing import Final

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import ParsedDocument
from utinix.pulse import METRICS

MIN_TEXT_CHARS: Final = 30
MIN_IMAGE_COVERAGE: Final = 0.5
MAX_GARBLED_RATIO: Final = 0.30

_GARBLED_CATEGORIES: Final = frozenset({"Cc", "Cs", "Co"})
_ALLOWED_CONTROL: Final = frozenset("\t\n\r")


def _is_garbled(char: str) -> bool:
    if char == "\ufffd":
        return True
    return char not in _ALLOWED_CONTROL and unicodedata.category(char) in _GARBLED_CATEGORIES


def _garbled_pages(document: ParsedDocument) -> frozenset[int]:
    totals: dict[int, int] = {}
    garbled: dict[int, int] = {}
    for block in document.blocks:
        if block.page is None:
            continue
        totals[block.page] = totals.get(block.page, 0) + len(block.text)
        garbled[block.page] = garbled.get(block.page, 0) + sum(map(_is_garbled, block.text))
    return frozenset(
        page
        for page, total in totals.items()
        if total and garbled[page] / total > MAX_GARBLED_RATIO
    )


def _classify(document: ParsedDocument) -> tuple[tuple[int, ...], int]:
    """Return (pages needing OCR, count of pages with a usable text layer)."""
    garbled = _garbled_pages(document)
    needs: list[int] = []
    usable = 0
    for facts in document.pages:
        is_garbled = facts.page in garbled
        scanned = facts.text_chars < MIN_TEXT_CHARS and facts.image_coverage > MIN_IMAGE_COVERAGE
        if scanned or is_garbled:
            needs.append(facts.page)
        elif facts.text_chars >= MIN_TEXT_CHARS:
            usable += 1
    return tuple(needs), usable


def pages_needing_ocr(document: ParsedDocument) -> tuple[int, ...]:
    """Page numbers that are mostly image with little text, or whose text is garbled."""
    return _classify(document)[0]


def check_text_layer(document: ParsedDocument) -> None:
    """Raise when pages need OCR: `no_text_layer` if none is readable, else `needs_ocr`."""
    needs, usable = _classify(document)
    if not needs:
        return
    METRICS.lens_pages_needing_ocr(len(needs))
    if usable == 0:
        raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_text_layer")
    raise IngestionError(FailureReason.EXTRACTION_FAILED, "needs_ocr")
