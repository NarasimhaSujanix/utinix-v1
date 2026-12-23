"""PPTX extraction: each slide is a page; its title a heading; text frames and tables in order.

A slide table renders as `header: value` rows like every other table. Speaker notes, comments
and document properties are not read: the author's own properties carry names and paths (I-1).

Bounds: the declared unpacked size is capped before python-pptx sees the package (a zip bomb),
its lxml parser does not resolve entities, and the slide count is capped. Every failure is a
typed `IngestionError`; none carries slide text.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import replace
from typing import Any

from pptx import Presentation
from pptx.exc import PackageNotFoundError

from utinix.lens.internal.detect import (
    PPTX_MEDIA_TYPE,
    declared_unpacked_size,
    is_encrypted_office,
)
from utinix.lens.internal.extractors.rows import output_limit, render_rows
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({PPTX_MEDIA_TYPE})
MAX_UNPACKED_BYTES = 256 * 1024 * 1024
MAX_SLIDES = 2_000
# AttributeError: a [Content_Types].xml that parses but is not a content-type map.
_OPEN_ERRORS = (
    PackageNotFoundError,
    zipfile.BadZipFile,
    KeyError,
    ValueError,
    SyntaxError,
    AttributeError,
)


def _leaf_shapes(shapes: Iterable[Any]) -> Iterator[Any]:
    for shape in shapes:
        if getattr(shape, "shapes", None) is not None:  # a group
            yield from _leaf_shapes(shape.shapes)
        else:
            yield shape


def _slide_blocks(slide: Any, number: int) -> list[Block]:
    title_shape = slide.shapes.title
    title = " ".join(title_shape.text_frame.text.split()) if title_shape is not None else ""
    path = (title,) if title else ()
    blocks = [Block(kind=BlockKind.HEADING, text=title, page=number, path=path)] if title else []
    for shape in _leaf_shapes(slide.shapes):
        if title_shape is not None and shape.shape_id == title_shape.shape_id:
            continue
        if getattr(shape, "has_table", False):
            rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
            rows = [r for r in rows if any(c.strip() for c in r)]
            if rows:
                chars = sum(len(c) for r in rows for c in r)
                lines = render_rows(rows[0], rows[1:], limit=output_limit(chars))
                blocks += [Block(BlockKind.TABLE, line, page=number, path=path) for line in lines]
        elif getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
            text = shape.text_frame.text.strip()
            blocks.append(Block(kind=BlockKind.PARAGRAPH, text=text, page=number, path=path))
    return blocks


class PptxExtractor:
    """Handles `.pptx`."""

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        if is_encrypted_office(payload):  # password-protected: an OLE container, not a ZIP
            raise IngestionError(FailureReason.ENCRYPTED, "office_encrypted")
        size = declared_unpacked_size(payload)
        if size is None:
            raise IngestionError(FailureReason.CORRUPT, "pptx_invalid")
        if size > MAX_UNPACKED_BYTES:
            raise IngestionError(FailureReason.TOO_LARGE, "pptx_unpacked_cap_exceeded")
        try:
            slides = list(Presentation(io.BytesIO(payload)).slides)
            if len(slides) > MAX_SLIDES:
                raise IngestionError(FailureReason.TOO_LARGE, "pptx_slide_cap_exceeded")
            blocks = [b for n, slide in enumerate(slides, start=1) for b in _slide_blocks(slide, n)]
        except _OPEN_ERRORS:
            raise IngestionError(FailureReason.CORRUPT, "pptx_invalid") from None
        return ParsedDocument(meta=replace(meta, page_count=len(slides)), blocks=tuple(blocks))
