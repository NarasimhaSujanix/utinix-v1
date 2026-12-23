"""Page boxes: PDF-space rectangles to 0-1 boxes in the orientation the page is shown in.

A box lets a citation highlight its quote on the page. It is optional everywhere: an extractor
that cannot place text gives none and nothing downstream needs it. Every function here is total:
a degenerate page, a NaN or an infinity gives no box, never an exception or a division by zero.
Boxes are numbers, never document text, so nothing here can leak content (I-1).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from typing import Final

from utinix.lens.internal.model import Box

MAX_BOXES_PER_CHUNK: Final = 256
_PLACES: Final = 4  # 0.0001 of a page is far below a pixel and keeps stored boxes small


def clamp_box(page: int, x0: float, y0: float, x1: float, y1: float) -> Box | None:
    """A box clamped into the page, or None when it is degenerate (no area, NaN or infinite)."""
    if page < 1 or not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        return None
    left, right = sorted(round(min(max(v, 0.0), 1.0), _PLACES) for v in (x0, x1))
    top, bottom = sorted(round(min(max(v, 0.0), 1.0), _PLACES) for v in (y0, y1))
    if right <= left or bottom <= top:
        return None
    return Box(page, left, top, right, bottom)


def pdf_box(
    page: int, rect: Sequence[float], page_box: Sequence[float], rotation: int
) -> Box | None:
    """A PDF-space rect (left, bottom, right, top) as a 0-1 top-left box in display orientation.

    `page_box` is the page's visible box (the crop box inside the media box), so its offset is
    removed; `rotation` is the page's /Rotate, applied clockwise. A zero-area or non-finite page
    box gives None.
    """
    left, bottom, right, top = page_box
    width, height = right - left, top - bottom
    if not (math.isfinite(width) and math.isfinite(height)) or width <= 0 or height <= 0:
        return None
    x0, x1 = (rect[0] - left) / width, (rect[2] - left) / width
    y0, y1 = (top - rect[3]) / height, (top - rect[1]) / height
    corners = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
    turn = rotation % 360
    if turn == 90:
        corners = [(1 - y, x) for x, y in corners]
    elif turn == 180:
        corners = [(1 - x, 1 - y) for x, y in corners]
    elif turn == 270:
        corners = [(y, 1 - x) for x, y in corners]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return clamp_box(page, min(xs), min(ys), max(xs), max(ys))


def merge_boxes(boxes: Iterable[Box], limit: int = MAX_BOXES_PER_CHUNK) -> tuple[Box, ...]:
    """The distinct boxes in reading order, at most `limit`.

    Over the limit, each page's boxes are merged into their bounding box (the union per page);
    only if there are still too many pages' worth are the first `limit` kept.
    """
    distinct = list(dict.fromkeys(boxes))
    if len(distinct) <= limit:
        return tuple(distinct)
    merged: dict[int, Box] = {}
    for box in distinct:
        held = merged.get(box.page)
        merged[box.page] = (
            box
            if held is None
            else Box(
                box.page,
                min(held.x0, box.x0),
                min(held.y0, box.y0),
                max(held.x1, box.x1),
                max(held.y1, box.y1),
            )
        )
    return tuple(merged.values())[:limit]
