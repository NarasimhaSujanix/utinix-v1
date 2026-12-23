"""The JSON wire format between the parser child process and the parent.

The child is the part of the system that opens hostile files, so the parent treats everything
it sends as untrusted input: JSON only (never pickle), a closed set of keys, exact types, and
a result rebuilt into the parent's own dataclasses. The document's title, dates and media type
come from the parent's seed, never from the child. A failure is a `FailureReason` plus a
`detail_code` slug, so a wire failure cannot carry document text (I-1); a child may not
declare an outage, because only the parent decides what is retryable.

Validation is by hand (`isinstance` plus closed key sets): no schema library at runtime.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import cast

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, PageFacts, ParsedDocument

WIRE_VERSION = 1
INT4_MAX = 2**31 - 1
_DETAIL_CODE = re.compile(r"[a-z0-9_.:-]{0,64}")
_DOCUMENT_KEYS = frozenset({"v", "page_count", "blocks", "pages"})
_BLOCK_KEYS = frozenset({"kind", "text", "page", "path"})
_PAGE_KEYS = frozenset({"page", "text_chars", "image_coverage", "path_segments", "legacy_font"})
_FAILURE_KEYS = frozenset({"reason", "detail_code"})


class WireError(ValueError):
    """The child sent something that is not the agreed format. Messages never echo content."""


def document_to_wire(document: ParsedDocument) -> dict[str, object]:
    """Encode a parsed document. The title and dates are deliberately not sent."""
    return {
        "v": WIRE_VERSION,
        "page_count": document.meta.page_count,
        "blocks": [
            {"kind": b.kind.value, "text": b.text, "page": b.page, "path": list(b.path)}
            for b in document.blocks
        ],
        "pages": [
            {
                "page": p.page,
                "text_chars": p.text_chars,
                "image_coverage": p.image_coverage,
                "path_segments": p.path_segments,
                "legacy_font": p.legacy_font,
            }
            for p in document.pages
        ],
    }


def _mapping(obj: object, keys: frozenset[str], what: str) -> dict[str, object]:
    if not isinstance(obj, dict):
        msg = f"wire {what}: wrong shape"
        raise WireError(msg)
    raw = cast("dict[str, object]", obj)
    if frozenset(raw) != keys:  # a non-str key can never equal a str key
        msg = f"wire {what}: wrong shape"
        raise WireError(msg)
    return raw


def _int(value: object, what: str, *, minimum: int, maximum: int = INT4_MAX) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        msg = f"wire {what}: bad integer"
        raise WireError(msg)
    return value


def _block(obj: object, page_max: int) -> Block:
    raw = _mapping(obj, _BLOCK_KEYS, "block")
    kind, text, page, path = raw["kind"], raw["text"], raw["page"], raw["path"]
    try:
        block_kind = BlockKind(kind) if isinstance(kind, str) else None
    except ValueError:
        block_kind = None
    if block_kind is None or not isinstance(text, str):
        msg = "wire block: bad kind or text"
        raise WireError(msg)
    parts = cast("list[object]", path) if isinstance(path, list) else None
    if parts is None or not all(isinstance(part, str) for part in parts):
        msg = "wire block: bad path"
        raise WireError(msg)
    return Block(
        block_kind,
        text,
        page=None if page is None else _int(page, "block page", minimum=1, maximum=page_max),
        path=tuple(str(part) for part in parts),
    )


def _page(obj: object, page_max: int) -> PageFacts:
    raw = _mapping(obj, _PAGE_KEYS, "page")
    coverage = raw["image_coverage"]
    if isinstance(coverage, bool) or not isinstance(coverage, (int, float)):
        msg = "wire page: bad coverage"
        raise WireError(msg)
    # Compare, never convert, first: a huge int would raise OverflowError in float(). NaN and
    # infinity fail the range check too.
    if not 0 <= coverage <= 1:
        msg = "wire page: coverage out of range"
        raise WireError(msg)
    legacy = raw["legacy_font"]
    if not isinstance(legacy, bool):
        msg = "wire page: bad legacy_font"
        raise WireError(msg)
    try:
        return PageFacts(
            _int(raw["page"], "page", minimum=1, maximum=page_max),
            _int(raw["text_chars"], "text_chars", minimum=0),
            float(coverage),
            _int(raw["path_segments"], "path_segments", minimum=0),
            legacy,
        )
    except ValueError as error:
        msg = "wire page: out of range"
        raise WireError(msg) from error


def document_from_wire(obj: object, seed: DocumentMeta) -> ParsedDocument:
    """Decode and validate a child's result; `meta` always derives from `seed`."""
    raw = _mapping(obj, _DOCUMENT_KEYS, "document")
    if type(raw["v"]) is not int or raw["v"] != WIRE_VERSION:
        msg = "wire document: unsupported version"
        raise WireError(msg)
    page_count = raw["page_count"]
    blocks, pages = raw["blocks"], raw["pages"]
    if not isinstance(blocks, list) or not isinstance(pages, list):
        msg = "wire document: blocks and pages must be lists"
        raise WireError(msg)
    count = None if page_count is None else _int(page_count, "page_count", minimum=0)
    page_max = INT4_MAX if count is None else count
    return ParsedDocument(
        meta=replace(seed, page_count=count),
        blocks=tuple(_block(b, page_max) for b in cast("list[object]", blocks)),
        pages=tuple(_page(p, page_max) for p in cast("list[object]", pages)),
    )


def failure_to_wire(error: IngestionError) -> dict[str, object]:
    """Encode a typed failure as its reason and detail slug, nothing else."""
    return {"reason": error.reason.value, "detail_code": error.detail_code}


def failure_from_wire(obj: object) -> IngestionError:
    """Decode a child's typed failure; refuse anything that could carry content or an outage."""
    raw = _mapping(obj, _FAILURE_KEYS, "failure")
    reason, detail = raw["reason"], raw["detail_code"]
    try:
        failure_reason = FailureReason(reason) if isinstance(reason, str) else None
    except ValueError:
        failure_reason = None
    if failure_reason is None or failure_reason is FailureReason.DEPENDENCY_UNAVAILABLE:
        msg = "wire failure: reason not allowed"
        raise WireError(msg)
    if not isinstance(detail, str) or _DETAIL_CODE.fullmatch(detail) is None:
        msg = "wire failure: detail_code is not a slug"
        raise WireError(msg)
    return IngestionError(failure_reason, detail)
