"""PPTX extraction: each slide is a page; its title a heading; text frames and tables in order.

A slide table renders as `header: value` rows like every other table. Speaker notes, comments
and document properties are not read: the author's own properties carry names and paths (I-1).

Bounds, all checked before python-pptx loads the package (it parses every part eagerly, and
lxml trees run about ten times the XML size): the declared unpacked size is capped well below
the XLSX cap, the slide count is counted from the zip directory, and a part holding an entity
declaration is refused. That byte scan is defence in depth only: it matches UTF-8 and misses
UTF-16 parts. The real protection is python-pptx's lxml parser, built with
`resolve_entities=False`, which never expands an entity whatever the encoding.
Every failure is a typed `IngestionError`; none carries slide text.

A slide's own pictures (`p:pic`, also inside groups) are reported as `PictureRef`s so that the
pipeline can send them to OCR; pictures on a master or a layout are decoration and are not.
Only a picture embedded in the package counts: a linked one would mean fetching a URL. A
picture that cannot be described is left out and never changes the text or fails the deck.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import replace
from typing import Any, cast

from pptx import Presentation
from pptx.exc import PackageNotFoundError
from pptx.oxml.ns import qn

from utinix.lens.internal.boxes import clamp_box
from utinix.lens.internal.detect import (
    PPTX_MEDIA_TYPE,
    ZIP_READ_ERRORS,
    declared_unpacked_size,
    is_encrypted_office,
    zip_part_names,
    zip_read_failure,
)
from utinix.lens.internal.extractors.office_pictures import PictureUse, collect_pictures
from utinix.lens.internal.extractors.rows import output_limit, render_rows
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, Box, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({PPTX_MEDIA_TYPE})
# 64 MiB: a real deck with embedded images is far smaller once the media (which python-pptx keeps
# as blobs, not trees) is counted, and XML parts are what lxml inflates.
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_SLIDES = 2_000
_SLIDE_PART = re.compile(r"^ppt/slides/slide\d+\.xml$")
_XML_PART = re.compile(r"\.(xml|rels)$")
# AttributeError: a [Content_Types].xml that parses but is not a content-type map.
_OPEN_ERRORS = (
    PackageNotFoundError,
    zipfile.BadZipFile,
    KeyError,
    ValueError,
    SyntaxError,
    AttributeError,
)


_PICTURE, _BLIP_FILL, _SHAPE_PROPS = qn("p:pic"), qn("p:blipFill"), qn("p:spPr")
_BLIP, _CROP, _XFRM, _OFFSET, _EXTENT = (
    qn("a:blip"),
    qn("a:srcRect"),
    qn("a:xfrm"),
    qn("a:off"),
    qn("a:ext"),
)
_EMBED, _SLIDE_SIZE = qn("r:embed"), qn("p:sldSz")
_EMU_DIGITS = 12  # a slide is at most 51,206,400 EMU a side; longer is not a measure


def _leaf_shapes(shapes: Iterable[Any], *, grouped: bool = False) -> Iterator[tuple[Any, bool]]:
    """Every shape that is not a group, in order, and whether it sits inside one."""
    for shape in shapes:
        if getattr(shape, "shapes", None) is not None:  # a group
            yield from _leaf_shapes(shape.shapes, grouped=True)
        else:
            yield shape, grouped


def _slide_blocks(
    slide: Any, number: int, pictures: list[tuple[Any, bool, int]] | None = None
) -> list[Block]:
    """The slide's blocks. Each picture shape met on the way is added to `pictures` with whether
    it is grouped and how many of the slide's blocks come before it."""
    title_shape = slide.shapes.title
    title = " ".join(title_shape.text_frame.text.split()) if title_shape is not None else ""
    path = (title,) if title else ()
    blocks = [Block(kind=BlockKind.HEADING, text=title, page=number, path=path)] if title else []
    for shape, grouped in _leaf_shapes(slide.shapes):
        element = getattr(shape, "element", None)
        if pictures is not None and getattr(element, "tag", None) == _PICTURE:
            pictures.append((element, grouped, len(blocks)))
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


def _emu(element: Any, name: str) -> int | None:
    """An EMU attribute as a number, or None when it is absent or not a plain small integer."""
    raw = element.get(name) if element is not None else None
    digits = raw.removeprefix("-") if isinstance(raw, str) else ""
    if not (digits.isascii() and digits.isdigit()) or len(digits) > _EMU_DIGITS:
        return None
    return int(cast("str", raw))


def _member(slide: Any, picture: Any) -> str | None:
    """The zip member a picture shape embeds; None for a linked picture or a dangling one."""
    fill = picture.find(_BLIP_FILL)
    blip = fill.find(_BLIP) if fill is not None else None
    rid = blip.get(_EMBED) if blip is not None else None
    if not isinstance(rid, str):
        return None
    try:
        relation = slide.part.rels[rid]
    except KeyError:
        return None
    return None if relation.is_external else str(relation.target_partname).removeprefix("/")


def _placement(
    picture: Any, page: int, slide_size: tuple[int, int] | None, *, grouped: bool
) -> tuple[Box | None, tuple[int, int] | None]:
    """Where a picture sits on its slide (the part of its frame that is on the slide), and the
    size it is shown at in EMU.

    Neither for a grouped picture (its numbers are in the group's own coordinates) or one
    without usable numbers. No box for a picture that is rotated, flipped or cropped: what it
    shows is then not its frame.
    """
    props = picture.find(_SHAPE_PROPS)
    xfrm = props.find(_XFRM) if props is not None else None
    if grouped or xfrm is None:
        return None, None
    offset, extent = xfrm.find(_OFFSET), xfrm.find(_EXTENT)
    left, top = _emu(offset, "x"), _emu(offset, "y")
    width, height = _emu(extent, "cx"), _emu(extent, "cy")
    if width is None or height is None or min(width, height) < 1:
        return None, None
    turned = (_emu(xfrm, "rot") or 0) != 0 or any(
        xfrm.get(flip) in ("1", "true") for flip in ("flipH", "flipV")
    )
    fill = picture.find(_BLIP_FILL)
    crop = fill.find(_CROP) if fill is not None else None
    cropped = crop is not None and any(crop.get(side) not in (None, "0") for side in "ltrb")
    if left is None or top is None or slide_size is None or turned or cropped:
        return None, (width, height)
    across, down = slide_size
    box = clamp_box(page, left / across, top / down, (left + width) / across, (top + height) / down)
    return box, (width, height)


def _slide_size(deck: Any) -> tuple[int, int] | None:
    """The slide's width and height in EMU, read from the XML so that a bad value is None."""
    size = deck.element.find(_SLIDE_SIZE)
    across, down = _emu(size, "cx"), _emu(size, "cy")
    return (across, down) if across and down and min(across, down) > 0 else None


def _picture_uses(
    found: Iterable[tuple[Any, Any, bool, int, int]], slide_size: tuple[int, int] | None
) -> list[PictureUse]:
    """Each picture shape as a use of a media part; a linked or dangling picture is left out."""
    uses: list[PictureUse] = []
    for slide, picture, grouped, page, after in found:
        member = _member(slide, picture)
        if member is not None:
            box, extent = _placement(picture, page, slide_size, grouped=grouped)
            uses.append(PictureUse(member, after, page, box, extent))
    return uses


def _refuse_entity_declarations(payload: bytes, names: list[str]) -> None:
    """Refuse a UTF-8 part that declares an entity (`<!ENTITY`; defence in depth)."""
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for name in names:
            if _XML_PART.search(name) and b"<!ENTITY" in archive.read(name):
                raise IngestionError(FailureReason.CORRUPT, "pptx_entity_declaration")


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
        names = zip_part_names(payload) or []
        if sum(1 for name in names if _SLIDE_PART.match(name)) > MAX_SLIDES:
            raise IngestionError(FailureReason.TOO_LARGE, "pptx_slide_cap_exceeded")
        try:
            _refuse_entity_declarations(payload, names)
            deck = Presentation(io.BytesIO(payload))
            slides = list(deck.slides)
            if len(slides) > MAX_SLIDES:
                raise IngestionError(FailureReason.TOO_LARGE, "pptx_slide_cap_exceeded")
            blocks: list[Block] = []
            found: list[tuple[Any, Any, bool, int, int]] = []
            for number, slide in enumerate(slides, start=1):
                pictures: list[tuple[Any, bool, int]] = []
                on_slide = _slide_blocks(slide, number, pictures)
                found += [(slide, pic, grp, number, len(blocks) + at) for pic, grp, at in pictures]
                blocks += on_slide
        except _OPEN_ERRORS:
            raise IngestionError(FailureReason.CORRUPT, "pptx_invalid") from None
        except ZIP_READ_ERRORS as error:
            raise zip_read_failure(error, "pptx_invalid") from None
        return ParsedDocument(
            meta=replace(meta, page_count=len(slides)),
            blocks=tuple(blocks),
            pictures=collect_pictures(payload, _picture_uses(found, _slide_size(deck))),
        )
