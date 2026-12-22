"""Effective dates read from a document's own text (AD-KN-13).

Only a date attached to a trigger phrase counts ("with effect from ...", "valid till ..."): an
order's issue date or a date inside a tariff table says nothing about when the document is in
force. Numeric dates are read day-first, the Indian convention, so "01.04.2026" is 1 April.
Two different trigger-attached dates on the same side are ambiguous, so that side is unset,
with two exceptions for a start date. Trigger phrases have a priority ("with effect from" beats
"valid from"; a Hindi "<date> से प्रभावी" beats both), and only the best phrase present counts.
A trigger that follows a supersession word ("superseding the order effective from ...") names
the earlier instrument's date, so it counts only when nothing else does. Numeric dates may have
a two-digit year (20yy, or 19yy from 70) and months may be written in Devanagari.

An end date is read more narrowly than a start date, because a wrong one takes a document out
of retrieval (or quarantines it, when already past). Three rules keep it to the document's own
validity statement:

- Table blocks are skipped: a "Valid upto" column is per row (a licence, a contract), not about
  the document.
- The trigger and its date must sit in the same block.
- The clause before the trigger must not name another instrument. "The earlier order shall
  remain in force till ..." is about that order, not this one; "This order shall remain in
  force till ...", "Valid till ..." or "... and shall remain in force until ..." are about this
  one. An instrument counts as this document only when "this", "these" or "present" qualifies
  it. This is a lexical check, not legal parsing: a clause it cannot place is skipped, so the
  end is left unset rather than taken from another instrument.

Nothing here logs or raises: a date found in the text is content (I-1).
"""

from __future__ import annotations

import re
from datetime import date

from utinix.lens.internal.model import BlockKind, DocumentMeta, ParsedDocument

_WINDOW = 40
# How far back from an end trigger to look for the clause that owns it.
_LOOKBACK = 160

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ),
        start=1,
    )
    for name in names
}
_MONTHS.update(
    {
        name: number
        for number, names in enumerate(
            (
                ("जनवरी",),
                ("फरवरी", "फ़रवरी", "फ़रवरी"),
                ("मार्च",),
                ("अप्रैल", "अप्रेल"),
                ("मई",),
                ("जून",),
                ("जुलाई",),
                ("अगस्त",),
                ("सितंबर", "सितम्बर"),
                ("अक्टूबर", "अक्तूबर"),
                ("नवंबर", "नवम्बर"),
                ("दिसंबर", "दिसम्बर"),
            ),
            start=1,
        )
        for name in names
    }
)
_MONTH = "(?P<{}>" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_ORD = r"(?:st|nd|rd|th)?"

_DATE_SOURCE = (
    rf"(?P<d1>\d{{1,2}}){_ORD}(?:\s+(?:day\s+)?(?:of\s+)?|-){_MONTH.format('m1')}(?:\s*,?\s+|-)(?P<y1>\d{{4}})\b"
    rf"|{_MONTH.format('m2')}\s+(?P<d2>\d{{1,2}}){_ORD}\s*,?\s+(?P<y2>\d{{4}})\b"
    r"|\b(?P<d3>\d{1,2})[./-](?P<m3>\d{1,2})[./-](?P<y3>\d{4}|\d{2})(?!\d)"
    r"|\b(?P<y4>\d{4})-(?P<m4>\d{2})-(?P<d4>\d{2})\b"
)
_DATE = re.compile(_DATE_SOURCE, re.IGNORECASE)

# Start triggers by priority, best first. The best phrase present decides the start date.
_FROM_RANKED = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"with\s+effect\s+from|w\.\s?e\.\s?f\.?|\bwef\b|effective\s+(?:from|on)"
        r"|come(?:s)?\s+into\s+(?:force|effect|operation)\s+(?:on|from|with\s+effect\s+from)"
        r"|in\s+force\s+from|takes\s+effect\s+(?:on|from)",
        r"effective\s+date\s*:|date\s+of\s+effect\s*:?",
        r"valid\s+from|applicable\s+(?:from|on)",
    )
)
# Hindi puts the date first: "01.04.2026 से प्रभावी" (effective from) or "से लागू" (in force from).
_FROM_HINDI = re.compile(rf"(?:{_DATE_SOURCE})\s*(?:तारीख\s+)?से\s+(?:प्रभावी|लागू)", re.IGNORECASE)
# Words that make a start trigger belong to an earlier instrument.
_SUPERSEDING = re.compile(
    r"supersed|replac|in\s+lieu|in\s+place\s+of|earlier|previous|prior|preceding|\bold\b",
    re.IGNORECASE,
)
_SUPERSEDE_LOOKBACK = 60
_TO = re.compile(
    r"valid\s+(?:till|until|up\s+to|upto)"
    r"|(?:shall\s+remain\s+)?in\s+force\s+(?:till|until|up\s+to)"
    r"|effective\s+(?:till|until|up\s+to)|expires\s+on",
    re.IGNORECASE,
)

# A sentence or clause boundary: punctuation, whitespace, then something that opens a sentence.
# "No." is excluded so "Order No. ERC/12" does not split. A boundary missed or invented here
# only changes which words the instrument check sees.
_CLAUSE_END = re.compile(r"(?<!\bNo)(?<!\bno)[.;:!?]\s+(?=[A-Z(\"'])")
# Documents that a sentence can be about other than this one. Rates, tariffs and schedules are
# left out: they are this document's content far more often than another document.
_INSTRUMENT = re.compile(
    r"(?<!\bin )\border\b|\bnotifications?\b|\bcirculars?\b|\bregulations?\b"
    r"|\bmemorandum\b|\bletters?\b|\bguidelines?\b|\bdirections?\b|\bdirectives?\b"
    r"|\bagreements?\b|\bcontracts?\b|\blicen[cs]es?\b|\bacts?\b|\brules\b|\bamendments?\b"
    r"|\borders\b",
    re.IGNORECASE,
)
# "this order", "these regulations", "the present Tariff Order": up to two words between.
_THIS = re.compile(r"\b(?:this|these|present)\b(?:\W+\w+){0,2}\W*$", re.IGNORECASE)


def _parse(match: re.Match[str]) -> date | None:
    groups = match.groupdict()
    try:
        if groups["d1"]:
            return date(int(groups["y1"]), _MONTHS[groups["m1"].lower()], int(groups["d1"]))
        if groups["m2"]:
            return date(int(groups["y2"]), _MONTHS[groups["m2"].lower()], int(groups["d2"]))
        if groups["d3"]:
            year = int(groups["y3"])
            if len(groups["y3"]) == 2:
                year += 1900 if year >= 70 else 2000
            return date(year, int(groups["m3"]), int(groups["d3"]))
        return date(int(groups["y4"]), int(groups["m4"]), int(groups["d4"]))
    except ValueError:
        return None


def _start_dates(text: str) -> set[date]:
    """The start dates under the best trigger phrase present, earlier instruments' dates last."""
    candidates: list[tuple[int, bool, date]] = []
    for match in _FROM_HINDI.finditer(text):
        parsed = _parse(match)
        if parsed is not None:
            candidates.append((0, False, parsed))
    for rank, trigger in enumerate(_FROM_RANKED, start=1):
        for hit in trigger.finditer(text):
            found = _DATE.search(text[hit.end() : hit.end() + _WINDOW])
            parsed = _parse(found) if found else None
            if parsed is not None:
                before = text[max(0, hit.start() - _SUPERSEDE_LOOKBACK) : hit.start()]
                candidates.append((rank, _SUPERSEDING.search(before) is not None, parsed))
    if any(not earlier for _, earlier, _ in candidates):
        candidates = [item for item in candidates if not item[1]]
    if not candidates:
        return set()
    best = min(rank for rank, _, _ in candidates)
    return {found for rank, _, found in candidates if rank == best}


def _about_another_instrument(clause: str) -> bool:
    """Whether the clause names an instrument that "this", "these" or "present" does not mark
    as the document itself."""
    return any(_THIS.search(clause, 0, hit.start()) is None for hit in _INSTRUMENT.finditer(clause))


def _own_end_dates(text: str) -> set[date]:
    """End dates whose trigger is in a clause about this document (see the module docstring)."""
    found: set[date] = set()
    for hit in _TO.finditer(text):
        before = text[max(0, hit.start() - _LOOKBACK) : hit.start()]
        boundaries = list(_CLAUSE_END.finditer(before))
        clause = before[boundaries[-1].end() :] if boundaries else before
        if _about_another_instrument(clause):
            continue
        match = _DATE.search(text[hit.end() : hit.end() + _WINDOW])
        parsed = _parse(match) if match else None
        if parsed is not None:
            found.add(parsed)
    return found


def _single(dates: set[date]) -> date | None:
    return next(iter(dates)) if len(dates) == 1 else None


def effective_dates(document: ParsedDocument) -> tuple[date | None, date | None]:
    """The (from, to) dates the document's text states, each None when absent or ambiguous."""
    text = " ".join(block.text for block in document.blocks)
    start = _single(_start_dates(text))
    end = _single(
        {
            found
            for block in document.blocks
            if block.kind is not BlockKind.TABLE
            for found in _own_end_dates(block.text)
        }
    )
    if start is not None and end is not None and end <= start:
        end = None
    return start, end


def resolve_window(
    job_from: date | None, job_to: date | None, meta: DocumentMeta
) -> tuple[date | None, date | None]:
    """The window to store: the request (system of record) wins, text only fills gaps."""
    start = job_from or meta.effective_from
    if job_to is not None:
        if job_from is None and start is not None and start >= job_to:
            start = None  # a text-derived start that contradicts the request's end
        return start, job_to
    end = meta.effective_to
    if end is not None and start is not None and end <= start:
        end = None
    return start, end
