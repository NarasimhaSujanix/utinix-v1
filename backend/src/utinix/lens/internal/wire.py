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

import math
import re
from dataclasses import replace
from typing import Final, cast

from utinix.lens.internal.boxes import MAX_BOXES_PER_CHUNK
from utinix.lens.internal.failures import RETRYABLE_REASONS, FailureReason, IngestionError
from utinix.lens.internal.model import (
    Block,
    BlockKind,
    Box,
    DocumentMeta,
    PageFacts,
    ParsedDocument,
    PictureFormat,
    PictureRef,
)
from utinix.pulse import METRICS

WIRE_VERSION = 1
INT4_MAX = 2**31 - 1
_DETAIL_CODE = re.compile(r"[a-z0-9_.:-]{0,64}")
_DOCUMENT_KEYS = frozenset({"v", "page_count", "blocks", "pages"})
_BLOCK_KEYS = frozenset({"kind", "text", "page", "path"})
_BOX_KEY = "boxes"  # optional: only a block that has boxes carries it
_PAGE_KEYS = frozenset({"page", "text_chars", "image_coverage", "path_segments", "legacy_font"})
_FAILURE_KEYS = frozenset({"reason", "detail_code"})
_PICTURES_KEY = "pictures"  # optional: only a document that has pictures carries it
_PICTURE_KEYS = frozenset(
    {
        "media",
        "after",
        "page",
        "width",
        "height",
        "size_bytes",
        "format",
        "box",
        "extent",
        "uses",
    }
)
_PICTURE_FORMATS: Final[dict[object, PictureFormat]] = {
    "png": "png",
    "jpeg": "jpeg",
    "other": "other",
}
MAX_WIRE_PICTURES: Final = 5_000


class WireError(ValueError):
    """The child sent something that is not the agreed format. Messages never echo content."""


def document_to_wire(document: ParsedDocument) -> dict[str, object]:
    """Encode a parsed document. The title and dates are deliberately not sent."""
    wire = _document_to_wire(document)
    if document.pictures:
        wire[_PICTURES_KEY] = [_picture_to_wire(p) for p in document.pictures]
    return wire


def _picture_to_wire(picture: PictureRef) -> dict[str, object]:
    box = picture.box
    return {
        "media": picture.media,
        "after": picture.after,
        "page": picture.page,
        "width": picture.width,
        "height": picture.height,
        "size_bytes": picture.size_bytes,
        "format": picture.format,
        "box": None if box is None else [box.page, box.x0, box.y0, box.x1, box.y1],
        "extent": None if picture.extent is None else list(picture.extent),
        "uses": picture.uses,
    }


def _document_to_wire(document: ParsedDocument) -> dict[str, object]:
    return {
        "v": WIRE_VERSION,
        "page_count": document.meta.page_count,
        "blocks": [_block_to_wire(b) for b in document.blocks],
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


def _block_to_wire(block: Block) -> dict[str, object]:
    wire: dict[str, object] = {
        "kind": block.kind.value,
        "text": block.text,
        "page": block.page,
        "path": list(block.path),
    }
    if block.boxes:
        wire[_BOX_KEY] = [[b.page, b.x0, b.y0, b.x1, b.y1] for b in block.boxes]
    return wire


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


def _box(item: object, page_max: int) -> Box | None:
    """One box from the child, or None when it is malformed: shape, finite, inside, with area."""
    row = cast("list[object]", item) if isinstance(item, list) else []
    coords = row[1:]
    if len(row) != 5 or not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in coords
    ):
        return None
    page = row[0]
    if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= page_max:
        return None
    x0, y0, x1, y1 = (float(cast("float", v)) for v in coords)
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        return None
    return Box(page, x0, y0, x1, y1)


def _boxes(obj: object, page_max: int) -> tuple[Box, ...]:
    """Boxes are optional data from an untrusted child: a malformed one is dropped and counted,
    never a reason to refuse the document. At most 256 are kept."""
    rows = cast("list[object]", obj) if isinstance(obj, list) else None
    if rows is None:
        METRICS.lens_quality_finding("dropped_box")
        return ()
    found = [_box(item, page_max) for item in rows[:MAX_BOXES_PER_CHUNK]]
    boxes = tuple(box for box in found if box is not None)
    dropped = len(rows) - len(boxes)
    if dropped:
        METRICS.lens_quality_finding("dropped_box", dropped)
    return boxes


def _block(obj: object, page_max: int) -> Block:
    has_boxes = isinstance(obj, dict) and _BOX_KEY in cast("dict[str, object]", obj)
    keys = frozenset({*_BLOCK_KEYS, _BOX_KEY}) if has_boxes else _BLOCK_KEYS
    raw = _mapping(cast("object", obj), keys, "block")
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
        boxes=_boxes(raw[_BOX_KEY], page_max) if has_boxes else (),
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


def _picture(obj: object, page_max: int) -> PictureRef:
    """One picture reference from the child. Unlike a block's boxes nothing here is dropped: a
    reference names bytes the parent will later ask for, so a bad one refuses the reply."""
    raw = _mapping(obj, _PICTURE_KEYS, "picture")
    page, box, extent = raw["page"], raw["box"], raw["extent"]
    slide = None if page is None else _int(page, "picture page", minimum=1, maximum=page_max)
    placed = None if box is None or slide is None else _box(box, slide)
    sides = cast("list[object]", extent) if isinstance(extent, list) else []
    kind = _PICTURE_FORMATS.get(raw["format"]) if isinstance(raw["format"], str) else None
    if (
        (box is not None and (placed is None or placed.page != slide))
        or (extent is not None and len(sides) != 2)
        or kind is None
    ):
        msg = "wire picture: bad box, extent or format"
        raise WireError(msg)
    try:
        return PictureRef(
            media=_int(raw["media"], "picture media", minimum=1),
            after=_int(raw["after"], "picture after", minimum=0),
            page=slide,
            width=_int(raw["width"], "picture width", minimum=0),
            height=_int(raw["height"], "picture height", minimum=0),
            # A zip directory states a size in up to eight bytes, and the hint is passed on as is.
            size_bytes=_int(raw["size_bytes"], "picture size", minimum=0, maximum=2**64 - 1),
            format=kind,
            box=placed,
            extent=None
            if extent is None
            else (
                _int(sides[0], "picture extent", minimum=1, maximum=2**63 - 1),
                _int(sides[1], "picture extent", minimum=1, maximum=2**63 - 1),
            ),
            uses=_int(raw["uses"], "picture uses", minimum=1),
        )
    except ValueError as error:
        msg = "wire picture: out of range"
        raise WireError(msg) from error


def _pictures(obj: object, page_max: int, block_count: int) -> tuple[PictureRef, ...]:
    """The optional picture list: at most 5,000, each media part once, in reading order."""
    rows = cast("list[object]", obj) if isinstance(obj, list) else None
    if rows is None or len(rows) > MAX_WIRE_PICTURES:
        msg = "wire pictures: not a list, or too many"
        raise WireError(msg)
    pictures = tuple(_picture(row, page_max) for row in rows)
    places = [picture.after for picture in pictures]
    if (
        places != sorted(places)
        or any(place > block_count for place in places)
        or len({picture.media for picture in pictures}) != len(pictures)
    ):
        msg = "wire pictures: out of order, past the last block, or repeated"
        raise WireError(msg)
    return pictures


def document_from_wire(obj: object, seed: DocumentMeta) -> ParsedDocument:
    """Decode and validate a child's result; `meta` always derives from `seed`."""
    has_pictures = isinstance(obj, dict) and _PICTURES_KEY in cast("dict[str, object]", obj)
    keys = frozenset({*_DOCUMENT_KEYS, _PICTURES_KEY}) if has_pictures else _DOCUMENT_KEYS
    raw = _mapping(cast("object", obj), keys, "document")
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
    decoded = tuple(_block(b, page_max) for b in cast("list[object]", blocks))
    return ParsedDocument(
        meta=replace(seed, page_count=count),
        blocks=decoded,
        pages=tuple(_page(p, page_max) for p in cast("list[object]", pages)),
        pictures=_pictures(raw[_PICTURES_KEY], page_max, len(decoded)) if has_pictures else (),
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
    if failure_reason is None or failure_reason in RETRYABLE_REASONS:
        msg = "wire failure: reason not allowed"
        raise WireError(msg)
    if not isinstance(detail, str) or _DETAIL_CODE.fullmatch(detail) is None:
        msg = "wire failure: detail_code is not a slug"
        raise WireError(msg)
    return IngestionError(failure_reason, detail)
