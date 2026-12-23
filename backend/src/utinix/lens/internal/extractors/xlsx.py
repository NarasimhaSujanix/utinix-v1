"""XLSX extraction: one heading per non-empty sheet, then its rows as `header: value` lines.

Formulas are never evaluated. A formula cell shows the value Excel cached; a workbook never
calculated by Excel has none, so the formula text is kept rather than an empty cell.

Bounds, because a workbook is an untrusted ZIP of XML: the declared unpacked size is capped
before openpyxl sees it (a zip bomb), openpyxl parses through defusedxml (entity declarations
raise), and the cells and rows read per sheet are capped (a one-cell file claiming a million
rows). Every failure is a typed `IngestionError`; none carries cell text (I-1).
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

from utinix.lens.internal.detect import (
    XLSX_MEDIA_TYPE,
    declared_unpacked_size,
    is_encrypted_office,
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
MAX_CELLS = 5_000_000
_MAX_SHEETS = 256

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


def _text(cached: object, written: object) -> str:
    """A cell's text: the cached value, else what was written (a never-calculated formula)."""
    value = written if cached is None else cached
    return "" if value is None else str(value)


def _merged_values(sheet: Any) -> dict[tuple[int, int], str]:
    """(row, column) -> the top-left value of the merged range that covers it."""
    out: dict[tuple[int, int], str] = {}
    for merged in sheet.merged_cells.ranges:
        top = sheet.cell(merged.min_row, merged.min_col).value
        if top is None:
            continue
        for row in range(merged.min_row, merged.max_row + 1):
            for col in range(merged.min_col, merged.max_col + 1):
                out[(row, col)] = str(top)
    return out


def _grouped_header(sheet: Any, first_row: int) -> bool:
    """True when the header row holds a cell merged across columns or down into the next row."""
    return any(
        m.min_row == first_row and (m.max_col > m.min_col or m.max_row > m.min_row)
        for m in sheet.merged_cells.ranges
    )


def _check_extent(sheet: Any) -> None:
    rows, cols = sheet.max_row or 0, sheet.max_column or 0
    if rows > DEFAULT_MAX_ROWS or rows * cols > MAX_CELLS:
        raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_too_large")


def _sheet_rows(values: Any, formulas: Any, *, full: bool) -> tuple[list[list[str]], list[int]]:
    """The sheet's non-blank rows as text, and each kept row's sheet row number."""
    _check_extent(values)
    merged = _merged_values(values) if full else {}
    rows: list[list[str]] = []
    numbers: list[int] = []
    cells = 0
    pairs = zip(
        values.iter_rows(values_only=True), formulas.iter_rows(values_only=True), strict=False
    )
    for number, (cached, written) in enumerate(pairs, start=1):
        cells += len(cached)
        if number > DEFAULT_MAX_ROWS or cells > MAX_CELLS:
            raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_too_large")
        row = [
            merged.get((number, col), "") if c is None and w is None else _text(c, w)
            for col, (c, w) in enumerate(zip(cached, written, strict=False), start=1)
        ]
        if any(cell.strip() for cell in row):
            rows.append(row)
            numbers.append(number)
    return rows, numbers


def _sheet_blocks(values: Any, formulas: Any, *, full: bool) -> list[Block]:
    rows, numbers = _sheet_rows(values, formulas, full=full)
    if not rows:
        return []  # an empty sheet is skipped
    path = (str(values.title),)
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
        full = size <= _FULL_MODE_BYTES
        try:
            values = openpyxl.load_workbook(io.BytesIO(payload), read_only=not full, data_only=True)
            formulas = openpyxl.load_workbook(io.BytesIO(payload), read_only=True, data_only=False)
        except _OPEN_ERRORS:  # SyntaxError: a malformed XML part
            raise IngestionError(FailureReason.CORRUPT, "xlsx_invalid") from None
        try:
            if len(values.worksheets) > _MAX_SHEETS:
                raise IngestionError(FailureReason.TOO_LARGE, "xlsx_sheet_cap_exceeded")
            blocks: list[Block] = []
            try:
                for sheet, raw in zip(values.worksheets, formulas.worksheets, strict=True):
                    blocks.extend(_sheet_blocks(sheet, raw, full=full))
            except _OPEN_ERRORS:
                raise IngestionError(FailureReason.CORRUPT, "xlsx_invalid") from None
        finally:
            values.close()
            formulas.close()
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
