"""CSV and TSV.

A spreadsheet row is not prose. Flattening a sheet into running text produces chunks that
retrieve badly and cite worse, because "4.5" means nothing without "rate". So each row becomes
one block rendered as `header: value` pairs, which stays meaningful when a single row is the
only thing a retrieval returns.

The row cap is not a nicety. The ingestion worker's memory budget is ~4 GiB and a single
exported sheet can hold millions of rows; without a bound, one file decides whether every
other document in the batch gets ingested.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence

from utinix.lens.internal.extractors.text import decode
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"text/csv", "text/tab-separated-values"})
_DELIMITERS = {"text/tab-separated-values": "\t", "text/csv": ","}
DEFAULT_MAX_ROWS = 50_000


def _render(headers: Sequence[str], row: Sequence[str]) -> str:
    """Render one row as `header: value` pairs, skipping blanks.

    A blank cell is omitted rather than rendered as `header: `, so an empty column does not
    become noise in every chunk derived from the sheet.
    """
    pairs: list[str] = []
    for index, cell in enumerate(row):
        value = cell.strip()
        if not value:
            continue
        header = headers[index].strip() if index < len(headers) else f"column_{index + 1}"
        pairs.append(f"{header or f'column_{index + 1}'}: {value}")
    return " | ".join(pairs)


class TabularExtractor:
    """Handles delimited data, one block per row, bounded by `max_rows`."""

    def __init__(self, max_rows: int = DEFAULT_MAX_ROWS) -> None:
        self._max_rows = max_rows

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        text = decode(payload)
        delimiter = _DELIMITERS.get(meta.media_type, ",")
        reader = csv.reader(text.splitlines(), delimiter=delimiter)

        try:
            headers = next(reader)
        except StopIteration:
            return ParsedDocument(meta=meta, blocks=())

        breadcrumb = (meta.title,) if meta.title else ()
        blocks: list[Block] = []
        for count, row in enumerate(reader, start=1):
            if count > self._max_rows:
                raise IngestionError(FailureReason.TOO_LARGE, "row_cap_exceeded")
            rendered = _render(headers, row)
            if rendered:
                blocks.append(Block(kind=BlockKind.TABLE, text=rendered, path=breadcrumb))
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
