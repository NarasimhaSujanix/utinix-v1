"""Page quality check: tells a scanned or garbled page from a page with a real text layer.

It is pure and works on `ParsedDocument.pages`, so it gates every paged document whichever
extractor produced it. A page is flagged (and would be OCR'd once OCR ships) when it is:
a scan (a picture with almost no text), a stamped scan (a picture whose thin text layer is a
signature stamp), text drawn as outlines (vector paths, no text layer), Indic text in a
non-Unicode font, garbled, or Hindi with spaces inside its words. A document where no page has
usable text is an empty document; one where most pages (over `MAX_OCR_PAGE_SHARE`) are flagged is
refused as needing OCR; with fewer, the picture pages are skipped and counted, and the readable
ones are indexed. Legacy-font text is always refused here; broken Hindi never is. A document with
real text but under `MIN_TOKENS_PER_PAGE` word tokens a readable page is refused as too thin.
Counts only, never text (I-1).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Final

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import PageRoute, ParsedDocument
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

# A document is refused for OCR only when MORE than this share of its pages need it. Below that
# the few picture pages (a photo cover, a full-bleed image) are skipped and the rest is indexed,
# since the pages still carry whatever real text they have. Exactly half is still ingested.
MAX_OCR_PAGE_SHARE: Final = 0.5

SCANNED: Final = "scanned"
STAMPED_SCAN: Final = "stamped_scan"
OUTLINES: Final = "outlines"
LEGACY_FONT: Final = "legacy_font"
GARBAGE: Final = "garbage"
BROKEN_HINDI: Final = "broken_hindi"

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

# In a PDF printed by a browser at some font sizes the Hindi glyphs do not have the widths the file
# states, and PDFium puts a space into the gaps: "avaka sh" for "avakash". Such text matches no
# search and cannot be quoted. The mark is one consonant alone after a word that ends in a vowel
# sign, where the false gaps are, and after at least two different words. The labels ka kha ga gha
# nga cha chha da ("Group ga") and the words na, va, ra, cha, chha and ma ("male") are left out.
# The rest were 3.3 % of the words and more on the broken pages measured. Sound text can still match
# (a roster of weekday letters, Sanskrit), so this only chooses the reader and never refuses.
_HINDI_WORD: Final = re.compile(r"[\u0900-\u0963\u0970-\u097f]+")
_LONE_CONSONANT: Final = re.compile(  # captures the word before it
    r"(?<![\u0900-\u0963\u0970-\u097f])([\u0900-\u0963\u0970-\u097f]*[\u0901-\u0903\u093e-\u094c])\s"
    r"[\u091c-\u0920\u0922-\u0927\u092a-\u092d\u092f\u0931-\u0934\u0936-\u0939](?=\s|[,\u0964]|$)"
)
_BROKEN_MIN_WORDS: Final = 20
_BROKEN_MIN_LONE: Final = 3
_BROKEN_SHARE: Final = 0.02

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


def broken_hindi(text: str) -> bool:
    """True when a text layer has spaces inside its Hindi words."""
    before = _LONE_CONSONANT.findall(text)
    words = len(_HINDI_WORD.findall(text))
    return (
        words >= _BROKEN_MIN_WORDS
        and len(before) >= max(_BROKEN_MIN_LONE, _BROKEN_SHARE * words)
        and len(set(before)) > 1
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
    """Pages to read by OCR, with why. A blank page needs none. Reason codes only, no text.

    A page OCR has already read (its route is no longer NATIVE) is never listed again: its
    text is judged by the OCR quality gate, and asking for the missing text layer a second
    time would refuse every scan the ladder had just read.
    """
    garbled = _garbled_pages(document)
    texts = _page_text(document)
    reasons: dict[int, str] = {}
    for facts in document.pages:
        if facts.route is not PageRoute.NATIVE:
            continue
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
        elif broken_hindi(texts.get(facts.page, "")):
            reasons[facts.page] = BROKEN_HINDI
    return reasons


def pages_needing_ocr(document: ParsedDocument) -> tuple[int, ...]:
    """Page numbers `ocr_reasons` names, in order."""
    return tuple(sorted(ocr_reasons(document)))


def _unreadable(reasons: Mapping[int, str]) -> dict[int, str]:
    """The pages whose text layer is no text at all. Broken Hindi is worse text, but text."""
    return {page: reason for page, reason in reasons.items() if reason != BROKEN_HINDI}


def check_text_layer(document: ParsedDocument) -> None:
    """Raise when no page is readable, a page is legacy-font text, or most pages need OCR.

    `legacy_font_needs_ocr` if any page is legacy-font text (its gibberish would pollute search),
    `no_text_layer` if no page is readable, `needs_ocr` only when more than `MAX_OCR_PAGE_SHARE`
    of the pages need OCR. Otherwise the document is ingested with the text of every page: a photo
    cover or a full-bleed image page in a designed brochure must not reject the whole document.
    `too_few_tokens_per_page` when the readable pages hold real text under the floor.
    Broken Hindi is counted but refuses nothing: the mark is a guess, and the text is there.
    """
    found = ocr_reasons(document)
    if found:
        METRICS.lens_pages_needing_ocr(len(found))
    reasons = _unreadable(found)
    if reasons:
        usable = sum(
            1 for f in document.pages if f.page not in reasons and f.text_chars >= MIN_TEXT_CHARS
        )
        if LEGACY_FONT in reasons.values():
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "legacy_font_needs_ocr")
        if usable == 0:
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_text_layer")
        if len(reasons) > MAX_OCR_PAGE_SHARE * len(document.pages):
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "needs_ocr")
    if document.pages:
        check_token_floor(document)


def check_token_floor(document: ParsedDocument) -> None:
    """Raise `too_few_tokens_per_page` when the text is under the floor, for any document type.

    An unpaged document counts as one page. Image pages (they need OCR, which is not built) are
    left out of both sides of the floor, so a brochure of mostly pictures is not asked for text it
    cannot have. Empty documents are not this check's business: the empty-document check owns
    them. Run after normalisation too, so a document it empties of running lines and boilerplate
    is refused instead of stored as a few stray chunks.
    """
    if document.blocks:
        reasons = _unreadable(ocr_reasons(document)) if document.pages else {}
        readable = max(1, len(document.pages) - len(reasons))
        tokens = sum(
            len(_TOKEN.findall(block.text))
            for block in document.blocks
            if block.page not in reasons
        )
        if tokens < readable * MIN_TOKENS_PER_PAGE:
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "too_few_tokens_per_page")
