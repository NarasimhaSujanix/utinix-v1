"""Clause and heading structure: what a citation names ("3.2.1", "(a)", "Annexure B").

Two readers share this module. `clause_level` reads a heading that an extractor already marked
(Docling). `structure_plain` reads text that has no marks at all (PDFium, pypdf, plain text):
it finds numbered clauses and headings on their own lines, splits a page's text there, and gives
every piece its breadcrumb. Every piece keeps its page, because a citation is a page plus a
clause.

All patterns are linear: bounded repeats over classes that do not overlap, no nested quantifiers.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import replace

from utinix.lens.internal.model import Block, BlockKind, ParsedDocument

# One level below the deepest numbered clause on the stack; see `clause_level`.
SUBCLAUSE = -1

_NUMBERED = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\.?(?:\s|$)")
_ROMAN = r"(?=[ivxlc])c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
_NAMED = re.compile(
    rf"^(?:annexure|annex|appendix|schedule)[\s-]+(?:[a-z]|\d{{1,3}}|{_ROMAN})(?:$|[\s:.\-\u2013(])",
    re.IGNORECASE,
)
_SUBCLAUSE = re.compile(r"^\((?:[a-z]{1,2}|[ivxlc]{1,6})\)(?:\s|$)", re.IGNORECASE)


def clause_level(text: str) -> int | None:
    """Heading level implied by a clause number, or None when the text has none.

    "3" is 1, "3.2" is 2, "3.2.1" is 3. Annexure, Annex, Appendix and Schedule are 1. A lettered
    or roman sub-clause such as "(a)" returns `SUBCLAUSE`: its level depends on the clause above
    it, which only the caller's stack knows.
    """
    stripped = text.strip()
    numbered = _NUMBERED.match(stripped)
    if numbered is not None:
        return numbered.group(1).count(".") + 1
    if _NAMED.match(stripped) is not None:
        return 1
    if _SUBCLAUSE.match(stripped) is not None:
        return SUBCLAUSE
    return None


# --------------------------------------------------------------------------- flat text

_CLAUSE = re.compile(
    r"^\s*((?:\d{1,3}\.)*\d{1,3}\.?|\((?:[a-z]{1,2}|[ivxl]{1,5})\)|"
    r"(?:annexure|annex|appendix|schedule|chapter|part|"
    # Hindi words: adhyay is chapter, khand is clause, bhag is part, anusuchi is schedule,
    # parishisht is annexure and dhara is section.
    "\u0905\u0927\u094d\u092f\u093e\u092f|\u0916\u0902\u0921|\u092d\u093e\u0917|"
    "\u0905\u0928\u0941\u0938\u0942\u091a\u0940|\u092a\u0930\u093f\u0936\u093f\u0937\u094d\u091f|"
    "\u0927\u093e\u0930\u093e"
    r")\s+[a-z0-9ivxl\u0966-\u096f]{1,6})(?=[\s:.)\-]|$)",
    re.IGNORECASE,
)

# Electrical quantity units: "11 kV Consumers" is not clause 11, "100 kVA and above" is not
# clause 100. One list, so the clause reader and any other reader of "<number> <unit>" agree.
ENERGY_UNITS = r"kv|kva|kvah|kvar|kvarh|kw|kwh|mw|mwh|mva|mvah|mvar|mvarh|gw|gwh|mu|mus|units?"
# A date ("15 March 2024", "1. Jan 2024") or an amount ("1.5 Lakh", "2.50 Per Unit") that starts
# a line is not a clause either.
_MONTHS = (
    r"january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec"
)
_AMOUNT_WORDS = r"lakhs?|lacs?|crores?|rupees?|rs|per|paise"
UNIT_AFTER = re.compile(
    r"\s*(?:%|(?:" + ENERGY_UNITS + r"|" + _MONTHS + r"|" + _AMOUNT_WORDS + r"|hp|amps?|"
    r"percent|days?|months?|years?|hours?|hrs?|km|mm|cm|sq\.?|ph|phase|nos?\.?)\b)",
    re.IGNORECASE,
)
# Single-letter units are also English words ("3 A licensee"), so they count only after a bare
# integer: V and W always, A only before the end of the line, punctuation or an electrical noun.
SINGLE_LETTER_UNIT = re.compile(
    r"\s*(?:[vw](?![a-z])|a(?:(?![a-z\s])|\s*$|\s+(?:fuse|supply|meter|breaker|mcb|load|current"
    r"|rating|connection|motor)\b))",
    re.IGNORECASE,
)
_MAX_NUMBER_PARTS = 3  # "10.2.3" is a clause; "192.168.0.127" is an address

# Sources whose text has no structure of its own: plain text and the PDF text layer.
# Formats whose extractors give text with no marks. A scanned image read by OCR is one of
# them: its blocks arrive flat, like a PDF page's, so both get the same clause structure.
FLAT_TEXT_MEDIA = frozenset({"text/plain", "application/pdf", "image/png", "image/jpeg"})
SUB_ITEM = re.compile(r"\s*\((?:[a-z]{1,2}|[ivxl]{1,5})\)", re.IGNORECASE)
_WRAP_MARKS = "-\u2010\u00ad\x02"
_SENTENCE_END = (".", ":", ";", ":-", "/-", "\u0964")
_NOT_HEADING_END = (".", ":", ";", ",", "\u0964")
_HEADING_LINE = 60  # a heading line with text after it is short
_HEADING_MAX = 100
_DOTTED_CLAUSE = re.compile(r"(?:\d{1,3}\.)+\d{0,3}\s+\S")  # "3. ", "2.1 ": never "24 Retail"


def clause_match(text: str) -> re.Match[str] | None:
    found = _CLAUSE.match(text)
    if found and found.group(1)[0].isdigit():
        if found.group(1).rstrip(".").count(".") >= _MAX_NUMBER_PARTS:
            return None
        if UNIT_AFTER.match(text, found.end()):
            return None
        if found.group(1).isdigit() and SINGLE_LETTER_UNIT.match(text, found.end()):
            return None
    return found


def clause_number(text: str) -> str | None:
    """The dotted number that starts `text` ("3.2" for "3.2. Rates"), or None for a named part
    (Annexure, Chapter, a Hindi word), a sub-item or text with no clause."""
    found = clause_match(text)
    if not found or not found.group(1)[0].isdigit():
        return None
    return found.group(1).rstrip(".")


def nest_path(path: tuple[str, ...], title: str) -> tuple[str, ...]:
    """`path` with the clause `title` added. Its parent is a numeric prefix of it: 3.2 sits under
    3, 3.2.1 under 3.2. Entries that are not a prefix are dropped, never kept as a parent, and no
    missing level is invented (3 then 3.2.1 gives 3, 3.2.1). A named part (Annexure B, a Hindi
    chapter) starts a top-level part, and a number nests under a named part."""
    if SUB_ITEM.match(title):
        # (a) nests under the current clause and replaces a sibling (b) before it.
        kept = list(path)
        if kept and SUB_ITEM.match(kept[-1]):
            kept.pop()
        return (*kept, title)
    number = clause_number(title)
    if number is None:
        return (title,)
    kept = list(path)
    while kept:
        parent = clause_number(kept[-1])
        if parent is None or number.startswith(parent + "."):
            break
        kept.pop()
    return (*kept, title)


def _is_text_heading(line: str) -> bool:
    """A plain-text line that is a clause heading: numbered or ANNEXURE, short, no full stop.
    Its first word is capitalised, or in a script without case (Devanagari, Telugu)."""
    if len(line) > _HEADING_MAX or "\n" in line or line.endswith(_NOT_HEADING_END):
        return False
    found = clause_match(line)
    if not found or found.group(1).startswith("("):
        return False
    rest = line[found.end() :].strip(" .:-)")
    return bool(rest) and rest[0].isalpha() and not rest[0].islower()


def _clause_token(line: str) -> str | None:
    """The number of a clause that starts this line ("3.1", "4", "Annexure B"), or None. A
    lettered or roman sub-item, "(a)" or "(iv)", is None: it stays inside its clause."""
    found = clause_match(line)
    if not found or found.group(1).startswith("("):
        return None
    rest = line[found.end() :].lstrip(" .:-)")
    if not rest or not rest[0].isalpha() or rest[0].islower():
        return None  # "30 of the Act" wrapped onto a new line is not clause 30
    return " ".join(found.group(1).split()).rstrip(".")


def _starts_segment(here: str, prev: str) -> bool:
    """True when the line `here`, after the non-empty line `prev`, starts a new segment."""
    # A line ending in a word-wrap hyphen ("HT-" / "2 Industrial") continues on the next one:
    # clean_text joins the two later.
    wrapped = len(prev) > 1 and prev[-1] in _WRAP_MARKS and prev[-2].isalnum()
    # ...unless the next line is a dotted clause number and a capitalised heading word
    # ("year 2024-" / "3. Security Deposit"): a wrap never continues as "3. ".
    dotted = bool(_DOTTED_CLAUSE.match(here) and _clause_token(here))
    if wrapped and not dotted:
        return False
    if _clause_token(here) and (
        prev.endswith(_SENTENCE_END) or _is_text_heading(prev) or (wrapped and dotted)
    ):
        return True
    return _is_text_heading(here) and len(here) <= _HEADING_LINE


def clause_lines(text: str) -> list[str]:
    """`text` cut where a numbered clause or a heading starts on a new line: after a line that
    ends a sentence, after a heading, or on a short heading line of its own."""
    segments: list[list[str]] = []
    prev = ""
    for line in text.split("\n"):
        here = line.strip()
        if not segments or (here and _starts_segment(here, prev)):
            segments.append([line])
        else:
            segments[-1].append(line)
        if here:
            prev = here
    return ["\n".join(s).strip("\n") for s in segments if "".join(s).strip()]


def structure_plain(document: ParsedDocument, running: Collection[int] = ()) -> ParsedDocument:
    """Clause structure for extractors that give none (PDFium, pypdf, plain text).

    A numbered heading line ("3. Security deposit", "Annexure B", Hindi "adhyay 1") becomes a
    HEADING. A paragraph that starts a numbered clause ("3.1 The licensee shall ...") gets the
    clause in its breadcrumb, so chunks never cross clauses. The page stays on every piece.
    Lettered sub-items stay in their clause. A document that already has headings or
    breadcrumbs is returned as it is. `running` holds indexes of running headers and footers:
    left alone, for the caller to drop, since as headings they would restart the breadcrumb on
    every page.
    """
    if document.meta.media_type not in FLAT_TEXT_MEDIA:
        return document  # DOCX, HTML, JSON, XML, sheets and slides carry their own structure
    if any(b.kind is BlockKind.HEADING or b.path for b in document.blocks):
        return document
    out: list[Block] = []
    path: tuple[str, ...] = ()
    for index, block in enumerate(document.blocks):
        if block.kind is not BlockKind.PARAGRAPH or index in running:
            out.append(replace(block, path=path))
            continue
        for segment in clause_lines(block.text):
            first, _, rest = segment.partition("\n")
            title = " ".join(first.split())
            following = rest.strip()[:1]
            if _is_text_heading(title) and (
                not following or (len(title) <= _HEADING_LINE and not following.islower())
            ):
                path = nest_path(path, title)
                out.append(Block(BlockKind.HEADING, title, block.page, path, block.boxes))
                if rest.strip():
                    out.append(Block(BlockKind.PARAGRAPH, rest, block.page, path, block.boxes))
                continue
            if token := _clause_token(title):
                path = nest_path(path, token)
            out.append(Block(BlockKind.PARAGRAPH, segment, block.page, path, block.boxes))
    return replace(document, blocks=tuple(out))
