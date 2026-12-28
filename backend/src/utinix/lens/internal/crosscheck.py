"""The digit cross-check: two independent readers must agree on a table's numbers.

A vision model reads a tariff table fluently and can still write 3.70 where the page says
3.10: it produces plausible text, and a plausible number is the most dangerous kind of wrong.
Line OCR makes different mistakes (it drops a line, it splits a cell) but it does not invent a
digit sequence that looks right. So for every table the vision model read, the numbers in it
are compared with the numbers line OCR finds inside the same box on the page. Agreement by
two readers that fail differently is strong evidence; disagreement is a reason to stop and
have a person look.

The comparison is a set of numbers, order and repeats ignored: the two readers cut cells and
lines differently, so position proves nothing, and a spanned cell repeats its value in every
cell it covers. Numbers are folded to one spelling first: Indic digits to ASCII, Indian and
Western grouping commas removed, so `1,87,000`, `187,000` and the same figure written in
Devanagari digits are one number.

Two kinds of disagreement, judged differently (`TableCheck.mismatch`):

- a substitution: one reader has a number the other lacks, and the other has one of the same
  length that differs in one digit or two, and in no more than half of them (3.10 against
  3.70, 1250 against 1205). That is what a misread digit looks like, and one is enough to
  stop, in a table of any size. Only numbers of three digits or more can be such a pair: any
  two one- or two-digit numbers are a character or two apart, so 40 and 60 prove nothing
  about each other.
- a number only one reader has, with no such twin. Line OCR drops a number or picks up a
  stray one on any page, so one of these is never a mismatch; more than a tenth of the table
  is. Short numbers are judged by this count alone, and so is a pair that differs in more
  than half its digits (1.95 against 1.59).

A finding holds a block id, a box and counts. It never holds a digit: a consumer number or an
Aadhaar number in a table is exactly what must not leave through a log line (I-1, I-6).

The work is bounded for a hostile reply: numbers come from the distinct cell texts (a span
can repeat one cell in every cell of the grid), each line of line OCR is read once however
many tables it lies in, and one page's check takes at most `MAX_WORK` steps. A table the
budget did not reach is reported as a mismatch: nobody has confirmed its numbers.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from operator import ne
from typing import Final

from utinix.lens.internal.docir import DocBlock, DocKind
from utinix.lens.internal.ocr import check_page
from utinix.lens.ports import OcrPage

MIN_NUMBERS: Final = 4
"""A table with fewer numbers than this is not checked: too little to tell a misread from the
ordinary noise of two readers cutting a page differently."""

MAX_DISAGREEMENT: Final = 0.10
"""The share of a table's numbers that only one of the readers may have. Line OCR itself
misses a few percent of cells on a clean scan; above this the table is not trusted."""

MAX_MISREAD: Final = 2
"""Two numbers of one length this many characters apart, or fewer, are one number misread,
when that is also no more than half their digits."""

MIN_TWIN_DIGITS: Final = 3
"""A number with fewer digits than this is never one of a substitution pair."""

MAX_PAIRED: Final = 2_000
"""The numbers of each side the search for substitutions looks at: the first this many."""

MAX_WORK: Final = 4_000_000
"""Steps one page's check may take over all its tables: a line looked at, a number looked up,
a character compared. A real page takes a few thousand."""

_BOX_MARGIN: Final = 0.01  # of the page: line boxes sit a hair outside a detected table box
_NUMBER: Final = re.compile(r"\d[\d,]*(?:\.\d+)?")


@dataclass(frozen=True, slots=True)
class TableCheck:
    """How one table's numbers compared. Counts and a place; never a value."""

    block_id: str
    page: int
    bbox: tuple[float, float, float, float]
    numbers: int
    """Distinct numbers in the vision model's table."""
    missing: int
    """Of those, how many line OCR did not find in the box."""
    extra: int
    """Numbers line OCR found in the box that the table does not have."""
    checked: bool
    """False when there was too little to compare (few numbers, or no lines in the box)."""
    substitutions: int = 0
    """Missing numbers with a twin among the extra ones (`_twins`). Counted among the first
    `MAX_PAIRED` of each side."""
    unfinished: bool = False
    """True when the page held more than one check may compare (`MAX_WORK`)."""

    @property
    def mismatch(self) -> bool:
        if self.unfinished:
            return True  # not confirmed is not agreed
        if not self.checked:
            return False
        # Rounded before the ceiling: 0.1 * 70 is a hair over 7 in binary.
        allowed = max(1, math.ceil(round(MAX_DISAGREEMENT * self.numbers, 9)))
        return self.substitutions > 0 or max(self.missing, self.extra) > allowed


@dataclass(slots=True)
class _Budget:
    """What is left of `MAX_WORK` for one page."""

    left: int = MAX_WORK

    def spend(self, steps: int) -> bool:
        """Take `steps`; False once the budget is overdrawn, and from then on."""
        self.left -= steps
        return self.left >= 0


def fold_digits(text: str) -> str:
    """`text` with every decimal digit of any script as its ASCII digit."""
    if text.isascii():
        return text
    return "".join(
        str(unicodedata.digit(ch)) if not ch.isascii() and unicodedata.category(ch) == "Nd" else ch
        for ch in text
    )


def numbers_in(text: str) -> Counter[str]:
    """The numbers in `text`, each in one canonical spelling, with how often it occurs.

    Grouping commas are removed, a trailing fractional zero run is kept (1.50 and 1.5 are
    different things on a tariff sheet: one is a typo of the other), leading zeros are kept
    (a consumer number is not a quantity).
    """
    found = _NUMBER.findall(fold_digits(text))
    return Counter(number.replace(",", "").rstrip(".") for number in found)


def _table_numbers(block: DocBlock) -> tuple[str, ...]:
    """The distinct numbers of a table, in the order they first appear. They are taken from
    the distinct cell texts: the grid repeats a spanned cell in every cell it covers, and the
    cells joined end to end can be thousands of times the text the reader sent."""
    if block.table is None:
        return tuple(numbers_in(block.text))
    cells = dict.fromkeys(cell for row in block.table.rows for cell in row)
    return tuple(numbers_in(" ".join(cells)))


def _digits(number: str) -> int:
    return len(number) - number.count(".")


def _can_pair(number: str) -> bool:
    """Whether a number has digits enough to be one of a substitution pair."""
    return _digits(number) >= MIN_TWIN_DIGITS


def _twins(number: str, other: str) -> bool:
    """Whether two numbers of one length are one number misread: at most `MAX_MISREAD`
    characters apart, and no more than half their digits. The decimal point is not a digit:
    12.50 against 12.05 is judged as 1250 against 1205 is."""
    apart = sum(map(ne, number, other))
    return apart <= MAX_MISREAD and 2 * apart <= _digits(number)


def _substitutions(missing: Sequence[str], extra: Sequence[str], budget: _Budget) -> int | None:
    """How many of `missing` have a twin in `extra`, or None when the budget ran out. Only
    numbers of one length are compared, and each comparison is paid for by its length."""
    by_length: dict[int, list[str]] = {}
    for number in extra[:MAX_PAIRED]:
        if _can_pair(number):
            by_length.setdefault(len(number), []).append(number)
    found = 0
    for number in missing[:MAX_PAIRED]:
        if not _can_pair(number):
            continue
        for other in by_length.get(len(number), ()):
            if not budget.spend(len(number)):
                return None
            if _twins(number, other):
                found += 1
                break
    return found


def _inside(
    line: tuple[float, float, float, float], box: tuple[float, float, float, float]
) -> bool:
    cx, cy = (line[0] + line[2]) / 2, (line[1] + line[3]) / 2
    return (
        box[0] - _BOX_MARGIN <= cx <= box[2] + _BOX_MARGIN
        and box[1] - _BOX_MARGIN <= cy <= box[3] + _BOX_MARGIN
    )


def cross_check_tables(vlm_blocks: Sequence[DocBlock], lite: OcrPage) -> tuple[TableCheck, ...]:
    """Compare each of the vision model's tables on a page with line OCR of the same page.

    `lite` is the raw line-OCR page (pixel boxes); the tables' boxes are fractions of the page.
    A table with no box cannot be located and is reported unchecked. Raises `OcrReplyError`
    when `lite` is not a page that can be compared (`check_page`).
    """
    check_page(lite)
    lines = [
        (
            (
                region.bbox[0] / lite.width,
                region.bbox[1] / lite.height,
                region.bbox[2] / lite.width,
                region.bbox[3] / lite.height,
            ),
            tuple(numbers_in(region.content)),  # read once, whatever number of tables hold it
        )
        for region in lite.regions
        if region.bbox is not None
    ]
    budget = _Budget()
    checks: list[TableCheck] = []
    for block in vlm_blocks:
        if block.kind is not DocKind.TABLE or block.page is None:
            continue
        table_numbers = _table_numbers(block)
        total = len(table_numbers)
        bbox = block.bbox or (0.0, 0.0, 0.0, 0.0)
        unchecked = TableCheck(block.id, block.page, bbox, total, 0, 0, checked=False)
        if block.bbox is None or total < MIN_NUMBERS:
            checks.append(unchecked)
            continue
        unfinished = TableCheck(
            block.id, block.page, bbox, total, 0, 0, checked=False, unfinished=True
        )
        if not budget.spend(len(lines)):
            checks.append(unfinished)
            continue
        within = [numbers for box, numbers in lines if _inside(box, bbox)]
        if not within:
            checks.append(unchecked)
            continue
        if not budget.spend(total + sum(len(numbers) for numbers in within)):
            checks.append(unfinished)
            continue
        # Compare which numbers are there, not how many times.
        in_table = frozenset(table_numbers)
        in_lines = dict.fromkeys(number for numbers in within for number in numbers)
        missing = [number for number in table_numbers if number not in in_lines]
        extra = [number for number in in_lines if number not in in_table]
        twins = _substitutions(missing, extra, budget)
        if twins is None:
            checks.append(unfinished)
            continue
        checks.append(
            TableCheck(
                block.id,
                block.page,
                bbox,
                total,
                len(missing),
                len(extra),
                checked=True,
                substitutions=twins,
            )
        )
    return tuple(checks)
