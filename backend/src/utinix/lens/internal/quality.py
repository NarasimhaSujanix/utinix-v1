"""Page quality check: tells a scanned or garbled page from a page with a real text layer.

It is pure and works on `ParsedDocument.pages`, so it gates every paged document whichever
extractor produced it. A page is flagged (and would be OCR'd once OCR ships) when it is:
a scan (a picture with almost no text), a stamped scan (a picture whose thin text layer is a
signature stamp), text drawn as outlines (vector paths, no text layer), Indic text in a
non-Unicode font, or garbled. A document where no page has usable text is an empty document;
one where only some pages are flagged is a failed extraction, so the document is never indexed
with silent holes in it. A document with real text but under `MIN_TOKENS_PER_PAGE` word tokens
a page is refused as too thin. Counts only, never text (I-1).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import ParsedDocument
from utinix.pulse import METRICS

MIN_TEXT_CHARS: Final = 30
MIN_IMAGE_COVERAGE: Final = 0.5
MAX_GARBLED_RATIO: Final = 0.30
MIN_TOKENS_PER_PAGE: Final = 5
# A page mostly covered by a picture (auto-cropped phone scans and A4 on Legal stay well under a
# full page) with a thin text layer (two or three lines) is a scan carrying a stamp: e-Office and
# DSC-signed letters add "Digitally signed by ... Date:" as real text over the scan. A scan with a
# producer's full OCR layer (at least THIN_LAYER_CHARS characters) keeps that layer.
STAMPED_COVERAGE: Final = 0.5
THIN_LAYER_CHARS: Final = 300
# Text converted to outlines (CorelDraw, InDesign notices) has no text layer and no images, only
# vector paths. One compound path can hold every glyph, so path SEGMENTS are counted (a filled
# square is 5): a blank page or one with a few rules has a handful.
OUTLINE_SEGMENTS: Final = 600

SCANNED: Final = "scanned"
STAMPED_SCAN: Final = "stamped_scan"
OUTLINES: Final = "outlines"
LEGACY_FONT: Final = "legacy_font"
GARBAGE: Final = "garbage"

# A legacy layer in a font not known by name (renamed by a print driver: "TTE1A2B3C0t00") is
# found by its content. Kruti Dev-style fonts put Hindi glyphs on ASCII: their commonest words
# (ka, ke, ki, hai, mein, aur, tatha, se, ko, par) come out as tokens English never uses.
# Chanakya-style fonts put them on Latin-1 symbols and accented letters, far denser than in any
# European language. Either way the glyphs sit inside words ("fu;e").
_KRUTI_WORDS: Final = frozenset(
    {
        "dk", "ds", "dh", "gS", "gSa", "esa", "vkSj", "rFkk", "ls", "dks", "ij", "fd", ";g",
        "bl", "fd;k", "x;k", "tks", "Hkh", "fy,", "vFkok", "gksxk", "fy;k", "dj", "ugha", "gks",
    }
)  # fmt: skip
_MAPPED_INSIDE: Final = re.compile(r"[A-Za-z][;|~^{}\[\]\\]+[A-Za-z]")  # never in a European word
_INDIC: Final = re.compile(r"[\u0900-\u0d7f]")
_LEGACY_MIN_CHARS: Final = 60
_LEGACY_LATIN1_SHARE: Final = 0.10  # French, the densest common case, is about 4 % accented
_LEGACY_WORD_SHARE: Final = 0.06  # these words are 20-30 % of Hindi running text
_LEGACY_INSIDE_SHARE: Final = 0.12
_LEGACY_SCAN_CHARS: Final = 20_000  # characters of a page inspected

_TOKEN: Final = re.compile(r"\w+")
_GARBLED_CATEGORIES: Final = frozenset({"Cc", "Cs", "Co"})
_ALLOWED_CONTROL: Final = frozenset("\t\n\r")


def _is_garbled(char: str) -> bool:
    if char == "\ufffd":
        return True
    return char not in _ALLOWED_CONTROL and unicodedata.category(char) in _GARBLED_CATEGORIES


def legacy_text(text: str) -> bool:
    """True when a text layer reads like Indic text typed in a non-Unicode font."""
    sample = text[:_LEGACY_SCAN_CHARS]
    chars = "".join(sample.split())
    if len(chars) < _LEGACY_MIN_CHARS or len(_INDIC.findall(chars)) > 0.2 * len(chars):
        return False
    if sum("\u00a1" <= ch <= "\u00ff" for ch in chars) / len(chars) >= _LEGACY_LATIN1_SHARE:
        return True
    tokens = [token.strip(',.:!?"()') for token in sample.split()]
    tokens = [token for token in tokens if token]
    if len(tokens) < 10:
        return False
    words = sum(token in _KRUTI_WORDS for token in tokens)
    inside = sum(bool(_MAPPED_INSIDE.search(token)) for token in tokens)
    return (words >= 4 and words / len(tokens) >= _LEGACY_WORD_SHARE) or (
        inside / len(tokens) >= _LEGACY_INSIDE_SHARE
    )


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


def _page_text(document: ParsedDocument) -> dict[int, str]:
    parts: dict[int, list[str]] = {}
    for block in document.blocks:
        if block.page is not None:
            parts.setdefault(block.page, []).append(block.text)
    return {page: " ".join(texts) for page, texts in parts.items()}


def ocr_reasons(document: ParsedDocument) -> dict[int, str]:
    """Pages to read by OCR, with why. A blank page needs none. Reason codes only, no text."""
    garbled = _garbled_pages(document)
    texts = _page_text(document)
    reasons: dict[int, str] = {}
    for facts in document.pages:
        if facts.text_chars < MIN_TEXT_CHARS and facts.image_coverage > MIN_IMAGE_COVERAGE:
            reasons[facts.page] = SCANNED
        elif facts.image_coverage >= STAMPED_COVERAGE and facts.text_chars < THIN_LAYER_CHARS:
            reasons[facts.page] = STAMPED_SCAN
        elif facts.text_chars < THIN_LAYER_CHARS and facts.path_segments >= OUTLINE_SEGMENTS:
            reasons[facts.page] = OUTLINES
        elif facts.legacy_font or legacy_text(texts.get(facts.page, "")):
            reasons[facts.page] = LEGACY_FONT
        elif facts.page in garbled:
            reasons[facts.page] = GARBAGE
    return reasons


def pages_needing_ocr(document: ParsedDocument) -> tuple[int, ...]:
    """Page numbers that are scanned, drawn as outlines, in a legacy font or garbled."""
    return tuple(sorted(ocr_reasons(document)))


def check_text_layer(document: ParsedDocument) -> None:
    """Raise when pages need OCR (OCR is not built, so they are refused) or text is too thin.

    `no_text_layer` if no page is readable, `legacy_font_needs_ocr` if a page is legacy-font
    text, else `needs_ocr`. `too_few_tokens_per_page` when real text is under the floor.
    """
    reasons = ocr_reasons(document)
    if reasons:
        METRICS.lens_pages_needing_ocr(len(reasons))
        usable = sum(
            1 for f in document.pages if f.page not in reasons and f.text_chars >= MIN_TEXT_CHARS
        )
        if LEGACY_FONT in reasons.values():
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "legacy_font_needs_ocr")
        if usable == 0:
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_text_layer")
        raise IngestionError(FailureReason.EXTRACTION_FAILED, "needs_ocr")
    if document.pages:
        check_token_floor(document)


def check_token_floor(document: ParsedDocument) -> None:
    """Raise `too_few_tokens_per_page` when the text is under the floor, for any document type.

    An unpaged document counts as one page. Empty documents are not this check's business: the
    empty-document check owns them. Run after normalisation too, so a document it empties of
    running lines and boilerplate is refused instead of stored as a few stray chunks.
    """
    if document.blocks:
        tokens = sum(len(_TOKEN.findall(block.text)) for block in document.blocks)
        if tokens < max(1, len(document.pages)) * MIN_TOKENS_PER_PAGE:
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "too_few_tokens_per_page")
