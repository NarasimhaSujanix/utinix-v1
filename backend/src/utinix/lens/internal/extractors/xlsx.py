"""XLSX extraction: one heading per non-empty sheet, then its rows as `header: value` lines.

Formulas are never evaluated. A formula cell shows the value Excel cached; a workbook never
calculated by Excel has none, so the formula text is kept rather than an empty cell.

Bounds, because a workbook is an untrusted ZIP of XML: the declared unpacked size is capped
before openpyxl sees it (a zip bomb), openpyxl parses through defusedxml (entity declarations
raise), merged ranges are totalled from the sheet XML before openpyxl expands them (one
`<mergeCell ref="A1:XFD1048576"/>` would otherwise allocate every cell), the sheet count is
checked from the zip directory, and cells and rows are capped per sheet and across the whole
workbook (a one-cell file claiming a million rows). Every failure is a typed `IngestionError`;
none carries cell text (I-1).

Sheets: `veryHidden` sheets are skipped (they exist to be unreachable from Excel's UI); `hidden`
ones are read, often lookup tables, and their heading and path end in " (hidden)" so a citation
shows where the text came from.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Any

import openpyxl
from defusedxml import DefusedXmlException, ElementTree
from openpyxl.utils import range_boundaries
from openpyxl.utils.exceptions import InvalidFileException

from utinix.lens.internal.detect import (
    XLSX_MEDIA_TYPE,
    ZIP_READ_ERRORS,
    declared_unpacked_size,
    is_encrypted_office,
    zip_part_names,
    zip_read_failure,
)
from utinix.lens.internal.extractors.rows import (
    key_value_rows,
    output_limit,
    render_rows,
    stack_headers,
    subheader_rows,
)
from utinix.lens.internal.extractors.tabular import DEFAULT_MAX_ROWS
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({XLSX_MEDIA_TYPE})
_MIB = 1024 * 1024
MAX_UNPACKED_BYTES = 256 * _MIB
# Up to this much unpacked XML a workbook is opened in full mode, which knows merged ranges.
# Larger ones stream (read-only) and keep only a merged cell's top-left value.
_FULL_MODE_BYTES = 16 * _MIB
# Cells in one sheet (and the cells its merged ranges may cover), and across the whole workbook.
# A 4M-cell sheet measured 44 s and 1.3 GB RSS in one worker, hence 1M a sheet.
MAX_CELLS = 1_000_000
MAX_WORKBOOK_CELLS = 2_000_000
MAX_MERGES_PER_SHEET = 10_000
_MAX_SHEETS = 256
_SHEET_PART = re.compile(r"^xl/worksheets/[^/]+\.xml$")
HIDDEN_SUFFIX = " (hidden)"

# OSError: openpyxl's "no valid workbook part"; SyntaxError: a malformed XML part.
_OPEN_ERRORS = (
    InvalidFileException,
    zipfile.BadZipFile,
    KeyError,
    ValueError,
    TypeError,
    OSError,
    SyntaxError,
)
# What openpyxl raises while reading a sheet it already opened. Narrower than `_OPEN_ERRORS` so a
# defect in this module (a TypeError of ours) surfaces instead of being reported as corruption.
_SHEET_ERRORS = (ValueError, SyntaxError, zipfile.BadZipFile, KeyError)


@dataclass(slots=True)
class _CellBudget:
    """Cells left for the whole workbook, so many dense sheets cannot add up past the cap."""

    left: int

    def take(self, cells: int) -> None:
        self.left -= cells
        if self.left < 0:
            raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_too_large")


def _text(cached: object, written: object) -> str:
    """A cell's text: the cached value, else what was written (a never-calculated formula)."""
    value = written if cached is None else cached
    return "" if value is None else str(value)


def _check_merges(payload: bytes, names: list[str]) -> None:
    """Refuse a workbook whose merged ranges cover more than `MAX_CELLS` cells.

    openpyxl allocates a cell object for every cell of every merged range as it loads a sheet,
    so a ~5 KB file with `ref="A1:XFD1048576"` would exhaust memory before any of our code ran.
    The refs are totalled here from the sheet XML (defusedxml: entity declarations raise) first.
    """
    total = 0
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for name in names:
            if not _SHEET_PART.match(name):
                continue
            merges = 0
            with archive.open(name) as part:
                for _, element in ElementTree.iterparse(part):
                    if not element.tag.endswith("}mergeCell") and element.tag != "mergeCell":
                        continue
                    merges += 1
                    if merges > MAX_MERGES_PER_SHEET:
                        raise IngestionError(FailureReason.TOO_LARGE, "xlsx_too_many_merges")
                    bounds = range_boundaries(element.get("ref", ""))
                    if None in bounds:
                        raise ValueError("merge ref is not a cell range")
                    min_col, min_row, max_col, max_row = (int(v) for v in bounds if v is not None)
                    total += (max_col - min_col + 1) * (max_row - min_row + 1)
                    if total > MAX_CELLS:
                        raise IngestionError(FailureReason.TOO_LARGE, "xlsx_merge_too_large")
                    element.clear()


def _merged_values(sheet: Any) -> dict[tuple[int, int], str]:
    """(row, column) -> the top-left value of the merged range that covers it.

    Each range is clipped to the sheet's extent (checked by `_check_extent`), and the cells
    filled across all ranges are capped like every other cell.
    """
    out: dict[tuple[int, int], str] = {}
    max_row, max_col = sheet.max_row or 0, sheet.max_column or 0
    filled = 0
    for merged in sheet.merged_cells.ranges:
        top = sheet.cell(merged.min_row, merged.min_col).value
        if top is None:
            continue
        last_row, last_col = min(merged.max_row, max_row), min(merged.max_col, max_col)
        filled += max(0, last_row - merged.min_row + 1) * max(0, last_col - merged.min_col + 1)
        if filled > MAX_CELLS:
            raise IngestionError(FailureReason.TOO_LARGE, "xlsx_merge_too_large")
        for row in range(merged.min_row, last_row + 1):
            for col in range(merged.min_col, last_col + 1):
                out[(row, col)] = str(top)
    return out


def _grouped_header(sheet: Any, first_row: int) -> bool:
    """True when the header row holds a cell merged across columns or down into the next row."""
    return any(
        m.min_row == first_row and (m.max_col > m.min_col or m.max_row > m.min_row)
        for m in sheet.merged_cells.ranges
    )


def _check_extent(sheet: Any, budget: _CellBudget) -> None:
    rows, cols = sheet.max_row or 0, sheet.max_column or 0
    if rows > DEFAULT_MAX_ROWS or rows * cols > min(MAX_CELLS, budget.left):
        raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_too_large")


def _sheet_rows(
    values: Any, formulas: Any, *, full: bool, budget: _CellBudget
) -> tuple[list[list[str]], list[int]]:
    """The sheet's non-blank rows as text, and each kept row's sheet row number."""
    # A streamed sheet trusts its `<dimension>` tag and would silently drop rows past it. Reset it
    # so every row is read; the running row and cell counts below bound the work, not the tag.
    for streamed in (values, formulas):
        if hasattr(streamed, "reset_dimensions"):
            streamed.reset_dimensions()
    _check_extent(values, budget)
    merged = _merged_values(values) if full else {}
    rows: list[list[str]] = []
    numbers: list[int] = []
    pairs = zip(
        values.iter_rows(values_only=True), formulas.iter_rows(values_only=True), strict=False
    )
    for number, (cached, written) in enumerate(pairs, start=1):
        width = max(len(cached), len(written))  # a streamed row ends at its last cell
        budget.take(width)
        cached_row = (*cached, *([None] * (width - len(cached))))
        written_row = (*written, *([None] * (width - len(written))))
        if number > DEFAULT_MAX_ROWS:
            raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_too_large")
        row = [
            merged.get((number, col), "") if c is None and w is None else _text(c, w)
            for col, (c, w) in enumerate(zip(cached_row, written_row, strict=True), start=1)
        ]
        if any(cell.strip() for cell in row):
            rows.append(row)
            numbers.append(number)
    return rows, numbers


def _sheet_blocks(values: Any, formulas: Any, *, full: bool, budget: _CellBudget) -> list[Block]:
    rows, numbers = _sheet_rows(values, formulas, full=full, budget=budget)
    if not rows:
        return []  # an empty sheet is skipped
    hidden = HIDDEN_SUFFIX if values.sheet_state == "hidden" else ""
    path = (f"{values.title}{hidden}",)
    blocks = [Block(kind=BlockKind.HEADING, text=path[0], path=path)]
    pairs = key_value_rows(rows, header_possible=True)
    if pairs is not None:  # a label column and no header row
        return blocks + [Block(kind=BlockKind.TABLE, text=p, path=path) for p in pairs if p]
    # A header cell merged across columns (or down) is a group header: the rows under it hold
    # its sub-headers ("Energy charge" over slabs).
    head = subheader_rows(rows, full and _grouped_header(values, numbers[0]))
    headers = stack_headers(rows[:head]) if head > 1 else rows[0]
    chars = sum(len(c) for r in rows for c in r)
    lines = render_rows(headers, rows[head:], limit=output_limit(chars))
    return blocks + [Block(kind=BlockKind.TABLE, text=line, path=path) for line in lines]


def _open_workbooks(payload: bytes, names: list[str], *, full: bool) -> tuple[Any, Any]:
    """The cached-values and the written-formulas workbooks, or a typed failure."""
    try:
        if full:  # read-only mode never expands merged ranges
            _check_merges(payload, names)
        values = openpyxl.load_workbook(io.BytesIO(payload), read_only=not full, data_only=True)
        formulas = openpyxl.load_workbook(io.BytesIO(payload), read_only=True, data_only=False)
    except DefusedXmlException:  # an entity or DTD in a part: final, no other parser tries it
        raise IngestionError(FailureReason.CORRUPT, "xlsx_entity_declaration") from None
    except _OPEN_ERRORS:  # SyntaxError: a malformed XML part
        raise IngestionError(FailureReason.CORRUPT, "xlsx_invalid") from None
    except ZIP_READ_ERRORS as error:
        raise zip_read_failure(error, "xlsx_invalid") from None
    return values, formulas


class XlsxExtractor:
    """Handles `.xlsx`: sheets, merged headers, key-value sheets and cached formula values."""

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        if is_encrypted_office(payload):  # password-protected: an OLE container, not a ZIP
            raise IngestionError(FailureReason.ENCRYPTED, "office_encrypted")
        size = declared_unpacked_size(payload)
        if size is None:
            raise IngestionError(FailureReason.CORRUPT, "xlsx_invalid")
        if size > MAX_UNPACKED_BYTES:
            raise IngestionError(FailureReason.TOO_LARGE, "xlsx_unpacked_cap_exceeded")
        names = zip_part_names(payload) or []
        if sum(1 for name in names if _SHEET_PART.match(name)) > _MAX_SHEETS:
            raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_cap_exceeded")
        full = size <= _FULL_MODE_BYTES
        values, formulas = _open_workbooks(payload, names, full=full)
        try:
            if len(values.worksheets) > _MAX_SHEETS:
                raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_cap_exceeded")
            blocks: list[Block] = []
            budget = _CellBudget(MAX_WORKBOOK_CELLS)
            try:
                for sheet, raw in zip(values.worksheets, formulas.worksheets, strict=True):
                    if sheet.sheet_state == "veryHidden":  # unreachable from Excel's UI: skip
                        continue
                    blocks.extend(_sheet_blocks(sheet, raw, full=full, budget=budget))
            except DefusedXmlException:
                raise IngestionError(FailureReason.CORRUPT, "xlsx_entity_declaration") from None
            except _SHEET_ERRORS:
                raise IngestionError(FailureReason.CORRUPT, "xlsx_invalid") from None
            except ZIP_READ_ERRORS as error:
                raise zip_read_failure(error, "xlsx_invalid") from None
        finally:
            values.close()
            formulas.close()
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
