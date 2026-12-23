"""JSON extraction for chat-attached documents (ADR 0023).

JSON uploads are rarely prose: they are configuration dumps, inventory exports, API
responses. Each leaf (string, number, bool, null) becomes one ``PARAGRAPH`` block rendered
as ``path: value``, where ``path`` is the dotted key chain back to the root; the breadcrumb
mirrors the headings pattern in the text extractor, so a retrieved leaf stays meaningful
without the surrounding structure.

Load-bearing details:

- Recursion is bounded (``MAX_JSON_DEPTH``) to refuse a pathological file. A deep structure
  reports ``TOO_LARGE`` with a code, never raises ``RecursionError`` from under the pipeline.
- The whole payload must parse: no best-effort partial recovery, because a half-parsed
  document hides unindexed content from the user with no signal.
- Keys are already masked at ingress (Shield.mask runs on the extracted text); here we only
  cap the key path length in the rendered block (``MAX_PATH_LENGTH``) so an attacker-chosen
  nesting cannot blow up the chunker's line length.
- An array at the root whose items are objects is a list of records (an office directory, an
  export). Each record's scalar fields become one ``TABLE`` block, ``label: value | label:
  value``, so a value never loses the record it belongs to; nested values inside a record
  still render as their own ``path: value`` leaves. Every other shape keeps the leaf form.
- Keys and values are cleaned before they join a row: ``|``, ``:`` (``: `` in values) and line
  breaks become spaces, so a crafted key or value cannot forge a second ``label: value`` pair.
- Rendered text is capped at ``rows.output_limit`` of the input size (``json_output_too_large``),
  and an integer past Python's digit limit is a typed ``TOO_LARGE`` (``json_number_too_large``).
- Nesting deep enough to exhaust the JSON parser's own stack is the same typed ``TOO_LARGE``
  (``json_too_deep``) as the walker's cap.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import cast

from utinix.lens.internal.extractors.rows import output_limit
from utinix.lens.internal.extractors.text import render_row
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"application/json"})

MAX_JSON_DEPTH = 64
MAX_PATH_LENGTH = 200


def _render_scalar(value: object) -> str:
    """Render a JSON leaf back to its text form: strings stay unquoted, ``null`` is the word
    ``null``, bool is ``true``/``false``, numbers use Python's repr for stable round-trips."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    return str(value).strip()


def _clean_key(key: str) -> str:
    """A key as a row label: no separator or line break that could start another pair."""
    return " ".join(key.replace("|", " ").replace(":", " ").split())


def _clean_value(value: str) -> str:
    return " ".join(value.replace("|", " ").split()).replace(": ", " ")


def _is_leaf(value: object) -> bool:
    return not isinstance(value, (dict, list))


def _record_blocks(index: int, record: dict[object, object]) -> Iterator[Block]:
    """One record of a root array: its scalar fields as a single row, then its nested values
    as leaves under the record's index. Null and empty fields are left out of the row."""
    fields = [(str(k), v) for k, v in record.items() if _is_leaf(v) and v is not None]
    headers = [_clean_key(k) for k, _ in fields]
    line = render_row(headers, [_clean_value(_render_scalar(v)) for _, v in fields])
    if line:
        yield Block(kind=BlockKind.TABLE, text=line, path=())
    for key, child in record.items():
        if not _is_leaf(child):
            for path, rendered in _walk(child, [str(index), str(key)], depth=2):
                if rendered:
                    yield Block(
                        kind=BlockKind.PARAGRAPH, text=f"{_crumb(path)}: {rendered}", path=path
                    )


def _crumb(path: tuple[str, ...]) -> str:
    key = ".".join(path) if path else "value"
    if len(key) > MAX_PATH_LENGTH:
        # Keep the leaf but drop the overlong prefix: the chunker will still emit it under a
        # truncated path. Refusing the file would penalise a well-formed document for one
        # unusual key.
        key = "..." + key[-(MAX_PATH_LENGTH - 3) :]
    return key


def _walk(value: object, path: list[str], depth: int) -> Iterator[tuple[tuple[str, ...], str]]:
    """Yield ``(path, rendered_value)`` for every leaf, with ``path`` back to the root."""
    if depth > MAX_JSON_DEPTH:
        raise IngestionError(FailureReason.TOO_LARGE, "json_too_deep")
    if isinstance(value, dict):
        for key, child in cast("dict[object, object]", value).items():
            path.append(str(key))
            yield from _walk(child, path, depth + 1)
            path.pop()
    elif isinstance(value, list):
        for index, child in enumerate(cast("list[object]", value)):
            path.append(str(index))
            yield from _walk(child, path, depth + 1)
            path.pop()
    else:
        yield tuple(path), _render_scalar(value)


def _is_record_array(data: object) -> bool:
    if not isinstance(data, list):
        return False
    items = cast("list[object]", data)
    return bool(items) and all(isinstance(item, dict) for item in items)


def _blocks(data: object, limit: int) -> Iterator[Block]:
    rendered = 0
    for block in _unbounded_blocks(data):
        rendered += len(block.text)
        if rendered > limit:
            raise IngestionError(FailureReason.TOO_LARGE, "json_output_too_large")
        yield block


def _unbounded_blocks(data: object) -> Iterator[Block]:
    if _is_record_array(data):
        for index, item in enumerate(cast("list[object]", data)):
            yield from _record_blocks(index, cast("dict[object, object]", item))
        return
    for path, rendered in _walk(data, [], depth=0):
        if rendered:
            yield Block(kind=BlockKind.PARAGRAPH, text=f"{_crumb(path)}: {rendered}", path=path)


class JsonExtractor:
    """Handles ``application/json``. One block per leaf, keyed by its path; a root array of
    objects is one row per record."""

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise IngestionError(FailureReason.UNDECODABLE, "json_not_utf8") from error
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise IngestionError(FailureReason.CORRUPT, "json_parse_error") from error
        except RecursionError as error:
            raise IngestionError(FailureReason.TOO_LARGE, "json_too_deep") from error
        except ValueError as error:  # an integer longer than Python's digit limit
            raise IngestionError(FailureReason.TOO_LARGE, "json_number_too_large") from error

        blocks = list(_blocks(data, output_limit(len(payload))))
        if not blocks:
            # An empty object/array/list of nulls. The user needs to be told; silent empty
            # ingestion would make later answers look like the document is not there.
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "json_no_leaves")
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
