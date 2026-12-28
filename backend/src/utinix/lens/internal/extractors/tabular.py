"""CSV and TSV.

A spreadsheet row is not prose. Flattening a sheet into running text produces chunks that
retrieve badly and cite worse, because "4.5" means nothing without "rate". So each row becomes
one block rendered as `header: value` pairs, which stays meaningful when a single row is the
only thing a retrieval returns.

The caps are not a nicety. The ingestion worker's memory budget is ~4 GiB and a single
exported sheet can hold millions of rows; without a bound, one file decides whether every
other document in the batch gets ingested. There are two caps because they bound different
things: `max_bytes` is checked on the raw payload before anything is decoded, which is the
only bound that holds against a multi-GB export, and `max_rows` bounds how many blocks one
sheet may contribute once it is decodable.
"""

from __future__ import annotations

import csv
import io
import re

from utinix.lens.internal.extractors.rows import key_value_rows, output_limit, render_rows
from utinix.lens.internal.extractors.text import DEFAULT_MAX_BYTES, decode
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"text/csv", "text/tab-separated-values"})
_SNIFFED = (",", ";", "\t", "|")
_SNIFF_CHARS = 65_536
_SNIFF_LINES = 30
# Excel writes `sep=;` as a first line to name the delimiter; it is not a row.
_SEP_LINE = re.compile(r"sep=(.)[ \t]*\r?\n", re.IGNORECASE)
DEFAULT_MAX_ROWS = 50_000


def _count_outside_quotes(line: str, delimiter: str) -> int:
    count, quoted = 0, False
    for char in line:
        if char == '"':
            quoted = not quoted
        elif char == delimiter and not quoted:
            count += 1
    return count


def sniff_delimiter(text: str) -> str:
    """The delimiter that splits the first lines most consistently: `,` `;` tab or `|`.

    European exports use `;`, and `csv.Sniffer` guesses wrong too often. Defaults to a comma.
    """
    lines = [ln for ln in text[:_SNIFF_CHARS].splitlines()[:_SNIFF_LINES] if ln.strip()]
    best, best_score = ",", 0
    for delimiter in _SNIFFED:
        counts = [_count_outside_quotes(ln, delimiter) for ln in lines]
        if not counts or counts[0] == 0:
            continue
        score = sum(1 for c in counts if c == counts[0]) * 1000 + counts[0]
        if score > best_score:
            best, best_score = delimiter, score
    return best


class TabularExtractor:
    """Handles delimited data, one block per row, bounded by `max_rows`."""

    def __init__(
        self, max_rows: int = DEFAULT_MAX_ROWS, max_bytes: int = DEFAULT_MAX_BYTES
    ) -> None:
        self._max_rows = max_rows
        self._max_bytes = max_bytes

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        # Checked before `decode`, which would materialise the whole file as a str. The row cap
        # below cannot bound memory on its own: it counts rows that only exist once the file has
        # already been decoded, so a multi-GB export exhausts the worker before row one.
        if len(payload) > self._max_bytes:
            raise IngestionError(FailureReason.TOO_LARGE, "byte_cap_exceeded")
        text = decode(payload).lstrip("\ufeff")
        declared = _SEP_LINE.match(text)
        if declared:
            text = text[declared.end() :]
            delimiter = declared.group(1)
        elif meta.media_type == "text/tab-separated-values":
            delimiter = "\t"
        else:
            delimiter = sniff_delimiter(text)
        rows = self._read_rows(text, delimiter)
        if not rows:
            return ParsedDocument(meta=meta, blocks=())

        breadcrumb = (meta.title,) if meta.title else ()
        # A label column with no header row (a bill page exported to CSV) reads as
        # `label: value` lines, so shield sees each value under its own label.
        pairs = key_value_rows(rows, header_possible=True)
        lines = (
            pairs
            if pairs is not None
            else render_rows(rows[0], rows[1:], limit=output_limit(len(text)))
        )
        blocks = tuple(Block(kind=BlockKind.TABLE, text=line, path=breadcrumb) for line in lines)
        return ParsedDocument(meta=meta, blocks=blocks)

    def _read_rows(self, text: str, delimiter: str) -> list[list[str]]:
        # The reader gets a stream, never `splitlines()`. Pre-splitting breaks a record in two
        # places csv does not: inside a quoted field (deleting the newline glues words), and on
        # the characters `str.splitlines` adds beyond CR/LF (\x0b \x0c \x1c \x1d \x1e \x85
        # \u2028 \u2029). The second is the dangerous one: the remainder is re-rendered against
        # the header from index 0, publishing a value under the wrong column name.
        rows: list[list[str]] = []
        try:
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
                if not any(cell.strip() for cell in row):
                    continue
                # The header is row 0, so the cap counts data rows after it.
                if len(rows) > self._max_rows:
                    raise IngestionError(FailureReason.TOO_LARGE, "row_cap_exceeded")
                rows.append(row)
        except (csv.Error, ValueError) as error:  # ValueError: `sep="` or `sep=\r` is no delimiter
            if "field larger than field limit" in str(error):
                raise IngestionError(FailureReason.TOO_LARGE, "csv_field_too_large") from error
            raise IngestionError(FailureReason.CORRUPT, "csv_invalid") from error
        return rows
