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

from utinix.lens.internal.extractors.text import decode, render_row
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"text/csv", "text/tab-separated-values"})
_DELIMITERS = {"text/tab-separated-values": "\t", "text/csv": ","}
DEFAULT_MAX_ROWS = 50_000
DEFAULT_MAX_BYTES = 64 * 1024 * 1024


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
        text = decode(payload)
        delimiter = _DELIMITERS.get(meta.media_type, ",")
        # The reader gets a stream, never `splitlines()`. Pre-splitting breaks a record in two
        # places csv does not: inside a quoted field (deleting the newline glues words), and on
        # the characters `str.splitlines` adds beyond CR/LF (\x0b \x0c \x1c \x1d \x1e \x85
        # \u2028 \u2029). The second is the dangerous one: the remainder is re-rendered against
        # the header from index 0, publishing a value under the wrong column name.
        # `keepends=True` fixes neither, because the split itself is already wrong.
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)

        try:
            headers = next(reader)
        except StopIteration:
            return ParsedDocument(meta=meta, blocks=())

        breadcrumb = (meta.title,) if meta.title else ()
        blocks: list[Block] = []
        for count, row in enumerate(reader, start=1):
            if count > self._max_rows:
                raise IngestionError(FailureReason.TOO_LARGE, "row_cap_exceeded")
            rendered = render_row(headers, row)
            if rendered:
                blocks.append(Block(kind=BlockKind.TABLE, text=rendered, path=breadcrumb))
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
