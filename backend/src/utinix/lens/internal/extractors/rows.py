"""Row rendering shared by the tabular readers: header cleanup, stacking, key-value sheets.

These are pure functions over already-split cells, so CSV today and XLSX/DOCX tables later
render the same shapes. Nothing here masks: identifier masking belongs to shield, which reads
the `label: value` text this module renders.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence

from utinix.lens.internal.failures import FailureReason, IngestionError

# The breadcrumb separator: a single right-pointing angle quote. Stacked headers join with it so a
# column reads "group > band" the way a heading path does.
HEADER_JOIN = " "  # joins the levels of a grouped header into one row key

_MIB = 1024 * 1024
_OUTPUT_RATIO = 16  # rendered characters per input character (plus one MiB) ...
_OUTPUT_MAX = 256 * _MIB  # ... and never more than this: the header repeats on every row
MAX_HEADER_ROWS = 3
_LABEL_MAX = 60

_COLONS = ":\uff1a"
_NUMBER = re.compile(r"[-+(]?[\d,]*\.?\d+%?\)?")


def render_row(headers: Sequence[str], row: Sequence[str]) -> str:
    """Render one table row as `header: value` pairs, skipping blanks.

    Shared with the tabular extractor so an HTML table and a CSV of the same data produce
    comparable chunks: "4.5" means nothing without "rate", whichever format it arrived in.

    A blank cell is omitted rather than rendered as `header: `, so an empty column does not
    become noise in every chunk derived from the table. Blank cells still occupy their index,
    so a value is never published under a neighbour's column name.
    """
    pairs: list[str] = []
    for index, cell in enumerate(row):
        value = cell.strip()
        if not value:
            continue
        header = headers[index].strip() if index < len(headers) else f"column_{index + 1}"
        pairs.append(f"{header or f'column_{index + 1}'}: {value}")
    return " | ".join(pairs)


def key_tail(text: str) -> int | None:
    """Where the trailing colon run of a header or key cell starts, or None if it has none.

    "Consumer No:" must render as `Consumer No: v`, never `Consumer No:: v`; the Indian ":-"
    form counts too. The tail is one or more groups of colons, each optionally followed by one
    dash, with any whitespace between and after.

    It is a scan from the right and not a regular expression on purpose: the pattern it
    replaces, `(?:\\s*[:]+\\s*-?)+\\s*$`, took exponential time on a cell with a long run of
    colons that does not reach the end (24 colons: over a second; 40: hours).
    """
    end = len(text)
    while end and text[end - 1].isspace():
        end -= 1
    found: int | None = None
    while True:
        cut = end
        if cut and text[cut - 1] == "-":  # one dash, with whitespace between it and the colons
            cut -= 1
            while cut and text[cut - 1].isspace():
                cut -= 1
        begin = cut
        while begin and text[begin - 1] in _COLONS:
            begin -= 1
        if begin == cut:
            return found
        while begin and text[begin - 1].isspace():
            begin -= 1
        end = found = begin


def clean_key(cell: object) -> str:
    """A header or key cell as a label: whitespace collapsed, trailing colon removed."""
    label = " ".join(str(cell).split())
    return label[: key_tail(label)]


def clean_headers(raw: Sequence[str]) -> list[str]:
    """Clean header cells; a repeated name gets a suffix so `header: value` stays unambiguous."""
    seen: Counter[str] = Counter()
    out: list[str] = []
    for cell in raw:
        name = clean_key(cell)
        seen[name] += 1
        out.append(f"{name} ({seen[name]})" if name and seen[name] > 1 else name)
    return out


def stack_headers(rows: Sequence[Sequence[str]]) -> list[str]:
    """Header rows combined column by column: a group over its sub-headers reads group,
    HEADER_JOIN, band, so `Consumer No: 123` is one label Shield can read (a separator inside
    it would hide the label). A level that repeats an earlier one, as a merged cell does down a
    column, is kept once."""
    width = max((len(r) for r in rows), default=0)
    out: list[str] = []
    for col in range(width):
        parts: list[str] = []
        for row in rows:
            value = " ".join(str(row[col]).split()) if col < len(row) else ""
            if value and value not in parts:
                parts.append(value)
        out.append(HEADER_JOIN.join(parts))
    return out


def subheader_rows(rows: Sequence[Sequence[str]], merged_across: bool) -> int:
    """How many leading rows form the header of a table whose header cells were merged: the first
    row plus each next row with no number in it (a band `0-50` is text, a rate `1.95` is data).
    Without a merge the header is one row."""
    count = 1
    while (
        merged_across
        and count < min(len(rows) - 1, MAX_HEADER_ROWS)
        and any(str(c).strip() for c in rows[count])
        and not any(_numeric(str(c)) for c in rows[count] if str(c).strip())
    ):
        count += 1
    return count


def _numeric(value: str) -> bool:
    return bool(_NUMBER.fullmatch(value.strip()))


def _is_label(cell: str) -> bool:
    return 0 < len(cell) <= _LABEL_MAX and any(c.isalpha() for c in cell) and not _numeric(cell)


def key_value_rows(rows: Sequence[Sequence[object]], *, header_possible: bool) -> list[str] | None:
    """A two-column label/value table (a bill page, a form) as one `label: value` line per row,
    or None for any other shape.

    Every first cell must be a distinct label. Where a header row is the norm (CSV, XLSX) the
    table must also show it has none: a key ending in a colon, or a first value with a digit in
    it (`Name, Units` stays a header).
    """
    table: list[list[str]] = []
    for raw in rows:
        row = [" ".join(str(c).split()) for c in raw]
        while row and not row[-1]:
            row.pop()
        if not row:
            continue
        if len(row) > 2 or not _is_label(row[0]):  # a label and a value, nothing more
            return None
        table.append(row)
    keys = [clean_key(r[0]) for r in table]
    if not table or all(len(r) == 1 for r in table) or len(set(keys)) < len(keys):
        return None
    if header_possible and not (
        any(key_tail(r[0]) is not None for r in table)
        or (len(table[0]) > 1 and any(c.isdigit() for c in table[0][1]))
    ):
        return None
    return [render_row([clean_key(r[0])], r[1:]) if len(r) > 1 else clean_key(r[0]) for r in table]


def output_limit(input_chars: int) -> int:
    """How much text a table may render from `input_chars` of input: repeating the header on
    every row multiplies the text, a few times for a real table, thousands for a crafted one."""
    return min(_OUTPUT_RATIO * input_chars + _MIB, _OUTPUT_MAX)


def render_rows(
    headers: Sequence[str], rows: Iterable[Sequence[str]], *, limit: int | None
) -> list[str]:
    """One `header: value` line per non-blank row; a header-only table renders nothing. Past
    `limit` rendered characters the table is refused as a typed TOO_LARGE."""
    clean = clean_headers(headers)
    lines: list[str] = []
    total = 0
    for row in rows:
        line = render_row(clean, row)
        if not line:
            continue
        total += len(line)
        if limit is not None and total > limit:
            raise IngestionError(FailureReason.TOO_LARGE, "table_output_too_large")
        lines.append(line)
    return lines
