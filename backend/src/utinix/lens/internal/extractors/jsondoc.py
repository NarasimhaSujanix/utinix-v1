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
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import cast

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


class JsonExtractor:
    """Handles ``application/json``. One block per leaf, keyed by its path."""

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

        blocks: list[Block] = []
        try:
            for path, rendered in _walk(data, [], depth=0):
                if not rendered:
                    continue
                key = ".".join(path) if path else "value"
                if len(key) > MAX_PATH_LENGTH:
                    # Keep the leaf but drop the overlong prefix: the chunker will still
                    # emit it under a truncated path. Alternative is to refuse the file,
                    # but that penalises a well-formed document for one unusual key.
                    key = "..." + key[-(MAX_PATH_LENGTH - 3) :]
                blocks.append(Block(kind=BlockKind.PARAGRAPH, text=f"{key}: {rendered}", path=path))
        except IngestionError:
            raise
        if not blocks:
            # An empty object/array/list of nulls. The user needs to be told; silent empty
            # ingestion would make later answers look like the document is not there.
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "json_no_leaves")
        return ParsedDocument(meta=meta, blocks=tuple(blocks))
