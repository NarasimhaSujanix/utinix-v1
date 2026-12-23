"""Text normalization applied to every extracted block, whatever the format.

NFKC folds full-width digits and ligatures and leaves Devanagari and Telugu readable. Control
and format characters are removed because zero-width splitters and bidi overrides can hide an
identifier or an instruction from the masking and injection screens. ZWJ and ZWNJ stay only
between two Indic letters, where they shape a conjunct. Hyphenated line breaks are joined when
they are word wraps and kept when they are compounds. Whitespace is collapsed.

`normalize_document` first gives flat text (PDFium, plain text) its clause and heading structure
(see `structure`), then applies that to every block, then drops running headers and footers:
short paragraphs at the edge of a page whose digit-folded text repeats on most pages. It looks
at the cleaned text, so a header that differs only in spacing or a ligature still repeats.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import replace

from utinix.lens.internal.model import Block, BlockKind, ParsedDocument
from utinix.lens.internal.structure import structure_plain

_KEEP_FORMAT = frozenset({"\u200c", "\u200d"})  # ZWNJ/ZWJ shape Indic conjuncts (only there)
# A hyphen at a line end. PDFium reports a word-wrap hyphen as U+0002 and U+00AD is a soft
# hyphen: both always join with no hyphen. A hard hyphen ("-", U+2010) is ambiguous:
# "consump-\ntion" is a wrap, while "LT-\nindustrial", "11-\nkV", "self-\nfinancing" and
# "high-\nvoltage-level" are compounds. See _join_hyphen_break.
_HYPHEN_BREAK = re.compile(r"(?<=\w)(?P<mark>[-\u2010\u00ad\x02])[ \t]*\n[ \t]*(?P<next>\w)")
_SOFT_HYPHENS = "\u00ad\x02"
# Words written with a hyphen after them far more often than split by a wrap.
_COMPOUND_PREFIXES = frozenset({"self", "non", "cross", "well", "half", "quasi", "semi"})
_LEFT_WORD_REACH = 64  # bounded look-back: the join stays linear in the text


def _join_hyphen_break(m: re.Match[str]) -> str:
    """The text that replaces `<hyphen><line break><next letter>`.

    A hard hyphen is dropped only for a lower-case Latin word fragment followed by a lower-case
    letter. It is kept (no space) after an upper-case letter or a digit (LT-, 11-), after a
    compound prefix, inside a word that already has a hyphen, and before an upper-case letter
    or a digit (Sub-Station, 2023-24). Any other script keeps the break as a space.
    """
    mark, nxt = m["mark"], m["next"]
    if mark in _SOFT_HYPHENS:
        return nxt
    text, start = m.string, m.start()
    i = start
    stop = max(0, start - _LEFT_WORD_REACH)
    while i > stop and (text[i - 1].isalnum() or text[i - 1] in "-_"):
        i -= 1
    left = text[i:start]
    word = left.rsplit("-", 1)[-1]
    j = m.end()
    reach = min(len(text), j + _LEFT_WORD_REACH)
    while j < reach and (text[j].isalnum() or text[j] == "_"):
        j += 1
    hyphen_after = j < len(text) and text[j] == "-"  # "high-\nvoltage-level"
    if "a" <= nxt <= "z":
        wrap = (
            word.isascii()
            and word.isalpha()
            and word[-1].islower()
            and "-" not in left
            and not hyphen_after
            and word.lower() not in _COMPOUND_PREFIXES
        )
        return nxt if wrap else mark + nxt
    if nxt.isascii() and nxt.isalnum():
        return mark + nxt
    return m.group(0)


def _indic(ch: str) -> bool:
    return "\u0900" <= ch <= "\u0dff"


def clean_text(text: str) -> str:
    """NFKC, control and format characters out, hyphen breaks joined, whitespace collapsed.

    ZWJ/ZWNJ survive only BETWEEN two Indic letters; anywhere else ("Ig\\u200dnore",
    "2345\\u200d6789") they go.
    """
    text = _HYPHEN_BREAK.sub(_join_hyphen_break, unicodedata.normalize("NFKC", text))
    out: list[str] = []
    last = len(text) - 1
    for i, ch in enumerate(text):
        if ch in _KEEP_FORMAT:
            if 0 < i < last and _indic(text[i - 1]) and _indic(text[i + 1]):
                out.append(ch)
        elif ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf"):
            out.append(ch)
    return " ".join("".join(out).split())


_RUNNING_MAX_CHARS = 80  # a running line is short; a longer paragraph is content
_RUNNING_PAGE_SHARE = 0.6  # a running line is on at least this share of the pages
_MIN_PAGES_FOR_RUNNING = 3  # a line must be on at least this many pages, whatever the share
_DIGITS = re.compile(r"\d+")
# A number after one of these words numbers a part of the document, not the page.
_NUMBERED_PART = re.compile(
    r"\b(?:annex(?:ure)?|schedule|chapter|part|appendix|clause|section|"
    r"table|form|item|feeder|sl|s\.\s?no)\b",
    re.IGNORECASE,
)


def _running_key(text: str) -> str:
    return _DIGITS.sub("#", text.lower())


def _page_numbered(lines: Sequence[tuple[int, str]]) -> bool:
    """True when lines that fold to one key are a real running line.

    Identical lines qualify, as do lines differing only in numbers that move with the page
    (`Page 3 of 10`, `- 3 -`). Numbers that do not track the page (`Rs. 1234.50 for feeder 1`)
    or that number a part (`ANNEXURE - 3`) are content.
    """
    numbers = [(page, _DIGITS.findall(text)) for page, text in lines]
    width = len(numbers[0][1])
    if any(len(found) != width for _, found in numbers):
        return False
    for position in range(width):
        if len({found[position] for _, found in numbers}) == 1:
            continue  # the same number everywhere: a year, a total page count
        if len({int(found[position]) - page for page, found in numbers}) != 1:
            return False
        if _NUMBERED_PART.search(lines[0][1]):
            return False
    return True


def _running_lines(blocks: Sequence[Block], page_count: int | None) -> set[int]:
    """Indexes of short edge-of-page blocks that repeat on at least 60 % of the pages.

    Only the first or last two blocks of a page are candidates, and a block alone on its page
    is that page's content, never a running line. Headings are never dropped.
    """
    if not page_count or page_count < _MIN_PAGES_FOR_RUNNING:
        return set()
    by_page: dict[int, list[int]] = {}
    for i, block in enumerate(blocks):
        if block.page is not None and block.kind is not BlockKind.HEADING:
            by_page.setdefault(block.page, []).append(i)
    edges = {i for idx in by_page.values() if len(idx) > 1 for i in (*idx[:2], *idx[-2:])}
    groups: dict[str, list[int]] = {}
    for i in sorted(edges):
        block = blocks[i]
        if len(block.text) < _RUNNING_MAX_CHARS and block.kind in (
            BlockKind.PARAGRAPH,
            BlockKind.CAPTION,
        ):
            groups.setdefault(_running_key(block.text), []).append(i)
    out: set[int] = set()
    for members in groups.values():
        lines = [(blocks[i].page or 0, blocks[i].text) for i in members]
        pages = {page for page, _ in lines}
        if len(pages) >= max(
            _MIN_PAGES_FOR_RUNNING, _RUNNING_PAGE_SHARE * page_count
        ) and _page_numbered(lines):
            out.update(members)
    return out


def normalize_document(document: ParsedDocument) -> tuple[ParsedDocument, int]:
    """Same shape out of every extractor: clause structure for flat text, clean every block,
    drop running headers and footers.

    Returns the document and how many blocks were dropped (empty after cleaning, or running).
    The count is a number only; no text leaves this function (I-1).
    """
    # Structure first: it reads line breaks, which clean_text folds into spaces. A running
    # header is left as it is here, so it is dropped below instead of becoming a heading.
    flat = [replace(b, text=" ".join(b.text.split())) for b in document.blocks]
    structured = structure_plain(document, _running_lines(flat, document.meta.page_count))
    cleaned: list[Block] = []
    for block in structured.blocks:
        text = clean_text(block.text)
        if text:
            path = tuple(p for p in (clean_text(x) for x in block.path) if p)
            cleaned.append(replace(block, text=text, path=path))
    repeated = _running_lines(cleaned, document.meta.page_count)
    kept = tuple(b for i, b in enumerate(cleaned) if i not in repeated)
    return replace(structured, blocks=kept), len(structured.blocks) - len(kept)
