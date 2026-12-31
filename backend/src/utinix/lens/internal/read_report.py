"""What the pipeline learned about how well a file was read, as a `ReadReport`.

`ReadNotes` is filled in as the stages run, because a refusal leaves the pipeline as an error
and the document that was refused is the one its owner most needs to look at. Only counts, page
numbers and codes are kept (I-1); the notes never hold a block or a word.

A part of the file is clean when nothing about it is in doubt. A page is not clean when no
reader could read it, when the reader was guessing (`ocr_quality.is_unsure`), or when a table on
it has numbers two readers did not agree on or nobody could check. A native text layer that
passed the quality check is the file's own text, so it is clean.

This is how sure the readers were, not a measured accuracy: nobody has typed the page out to
compare it with. A page can be read with confidence and still be wrong.
"""

from __future__ import annotations

from collections import Counter
from itertools import groupby
from typing import Final

from utinix.lens.internal.crosscheck import MIN_NUMBERS
from utinix.lens.internal.detect import PDF_MEDIA_TYPE, XLSX_MEDIA_TYPE
from utinix.lens.internal.failures import MAX_FAILED_PAGES, FailureReason, FailureRecord
from utinix.lens.internal.intake import IMAGE_MEDIA_TYPES
from utinix.lens.internal.ladder import SCRIPT_NOT_READ, LadderResult
from utinix.lens.internal.model import BlockKind, ParsedDocument
from utinix.lens.internal.ocr_quality import script_of
from utinix.lens.internal.pictures import PictureResult
from utinix.lens.internal.quality import BROKEN_HINDI, ocr_reasons
from utinix.lens.ports import MAX_CONCERNS, SCRIPTS, Concern, Problem, ReadKind, ReadReport

MIN_SCRIPT_LETTERS: Final = 10
MIN_SCRIPT_SHARE: Final = 0.02
"""A script is reported when this much of the text is in it: a stray letter is not a script."""

_SPREADSHEETS: Final = frozenset({XLSX_MEDIA_TYPE, "text/csv", "text/tab-separated-values"})
_FAILED_PAGE: Final = {
    "digit_mismatch": Problem.TABLE_NUMBERS,
    SCRIPT_NOT_READ: Problem.SCRIPT_NOT_READ,
}
_MISSING: Final = {Problem.NOT_READ, Problem.SCRIPT_NOT_READ, Problem.PICTURE_NOT_READ}


def _kind(document: ParsedDocument) -> ReadKind:
    media_type = document.meta.media_type
    if media_type in IMAGE_MEDIA_TYPES:
        return ReadKind.SCANNED
    if media_type in _SPREADSHEETS:
        return ReadKind.SPREADSHEET
    if media_type != PDF_MEDIA_TYPE:
        return ReadKind.DOCUMENT
    # Broken Hindi is typed text whose words fell apart, not a picture of a page.
    pictures = [page for page, why in ocr_reasons(document).items() if why != BROKEN_HINDI]
    scanned = 2 * len(pictures) >= len(document.pages) > 0
    return ReadKind.SCANNED if scanned else ReadKind.TYPED


def _scripts(document: ParsedDocument) -> tuple[str, ...]:
    letters = Counter(script_of(char) for block in document.blocks for char in block.text)
    del letters[None]
    enough = max(MIN_SCRIPT_LETTERS, MIN_SCRIPT_SHARE * letters.total())
    return tuple(sorted(name for name, n in letters.items() if name in SCRIPTS and n >= enough))


def _native_tables(document: ParsedDocument, checked: set[int]) -> int:
    """Tables the file itself holds: rows that follow one another under one heading. The tables
    on `checked` pages were counted by the digit check."""
    rows = groupby(document.blocks, key=lambda b: (b.kind is BlockKind.TABLE, b.page, b.path))
    return sum(1 for (is_table, page, _), _ in rows if is_table and page not in checked)


class ReadNotes:
    """One file's notes. Each method is called once, by the stage it is named for."""

    def __init__(self) -> None:
        self._kind: ReadKind | None = None
        self._pages: int | None = None
        self._pictures = self._pictures_lost = self._pictures_unsure = 0
        self._tables = self._checked = 0
        self._doubtful: list[Concern] = []  # one for each table whose numbers are in doubt
        self._concerns: list[Concern] = []
        self._scripts: tuple[str, ...] = ()
        self._finished = False
        self._checked_pages: set[int] = set()

    def opened(self, document: ParsedDocument) -> None:
        self._kind = _kind(document)
        self._pages = document.meta.page_count or len(document.pages) or None

    def pages_read(self, document: ParsedDocument, result: LadderResult) -> None:
        """`document` as it was before OCR: a page that needed OCR and got none is not read.
        The exception is broken Hindi: its own text is kept, and in doubt."""
        reasons = ocr_reasons(document)
        self._concerns += [
            Concern(page, Problem.UNSURE if reasons[page] == BROKEN_HINDI else Problem.NOT_READ)
            for page in sorted(set(reasons) - set(result.routes) - set(result.unread))
        ]
        self._concerns += [
            Concern(page, _FAILED_PAGE.get(code, Problem.NOT_READ))
            for page, code in result.unread.items()
        ]
        self._concerns += [Concern(page, Problem.UNSURE) for page in result.unsure]
        self._checked = len(result.checks)
        self._checked_pages = {check.page for check in result.checks}
        for check in result.checks:
            if check.mismatch:
                self._doubtful.append(Concern(check.page, Problem.TABLE_NUMBERS))
            elif not check.checked and check.numbers >= MIN_NUMBERS:
                self._doubtful.append(Concern(check.page, Problem.TABLE_UNCHECKED))

    def pictures_read(self, result: PictureResult) -> None:
        self._pictures = result.read + result.without_text + result.lost
        self._pictures_lost, self._pictures_unsure = result.lost, result.unsure

    def lost(self) -> tuple[Concern, ...]:
        """What the reading left out: pages, and pictures (which have no page number)."""
        pictures = [Concern(None, Problem.PICTURE_NOT_READ)] if self._pictures_lost else []
        return tuple(c for c in [*self._concerns, *pictures] if c.problem in _MISSING)

    def finished(self, document: ParsedDocument) -> None:
        """The text is final. A failure from here on is not about reading the file."""
        self._finished = True
        self._scripts = _scripts(document)
        self._tables = self._checked + _native_tables(document, self._checked_pages)

    def report(self, failure: FailureRecord | None) -> ReadReport | None:
        """The report, or None for a file that was never opened: nothing was read, so there is
        nothing to say about reading it."""
        if self._kind is None or (failure and failure.reason is FailureReason.TOO_MANY_PAGES):
            return None
        concerns = [*self._concerns, *self._doubtful]
        parts = (self._pages or 1) + self._pictures
        whole = False
        if failure is not None and not self._finished:
            problem = _FAILED_PAGE.get(failure.detail_code, Problem.NOT_READ)
            concerns += [Concern(page, problem) for page in failure.pages]
            # No page named, or more than a failure can name: the whole file was not read.
            whole = not failure.pages or len(failure.pages) >= MAX_FAILED_PAGES
            if not failure.pages:
                concerns = [Concern(None, problem)]
        if self._pictures_lost:
            concerns.append(Concern(None, Problem.PICTURE_NOT_READ))
        if self._pictures_unsure:
            concerns.append(Concern(None, Problem.UNSURE))
        found = set(concerns)
        in_doubt = len({c.page for c in found if c.page is not None})
        in_doubt += self._pictures_lost + self._pictures_unsure
        # A page that is missing is named before one that is only in doubt, if not all fit.
        first = sorted(found, key=lambda c: (c.problem not in _MISSING, c.page or 0, c.problem))
        concerns = sorted(first[:MAX_CONCERNS], key=lambda c: (c.page or 0, c.problem))
        return ReadReport(
            kind=self._kind,
            pages=self._pages,
            parts=parts,
            clean=0 if whole else max(0, parts - in_doubt),
            tables=self._tables,
            tables_clean=max(0, self._tables - len(self._doubtful)),
            scripts=self._scripts,
            concerns=tuple(concerns),
        )
