"""Pictures embedded in PPTX and DOCX packages: which media part is which, and its bytes.

A slide or a Word page often carries its content as a picture (a scanned table, a screenshot of
an order). The text extractors cannot read those; they say where each picture sits
(`PictureRef`), and the pipeline later asks for the bytes of the ones worth sending to OCR.

Everything here uses stdlib `zipfile` alone: no XML is parsed and no Office library is imported.

- `media_part_names` is the one ordering of a package's media parts. An extractor numbers a
  picture by its place in that order and `OfficePictureReader` finds it again by the same
  number, so a picture crosses the sandbox boundary as a small integer and never as a string
  taken from the file (I-1).
- `collect_pictures` turns the uses an extractor saw into references, reading only the first
  bytes of each part for its format and pixel size. It never raises: a picture that cannot be
  described is left out, and the document's text is what it would have been without it.
- `OfficePictureReader` returns the bytes of the parts asked for, unchanged. It runs in the
  parser child, and every refusal is a typed `IngestionError`.

Member names are sorted and de-duplicated; a name the zip directory lists twice is read the way
`zipfile` (and so python-pptx) reads it, as its last entry.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from utinix.lens.internal.detect import ZIP_READ_ERRORS, zip_read_failure
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.intake import jpeg_size, png_size
from utinix.lens.internal.model import Box, PictureFormat, PictureRef
from utinix.lens.ports import MAX_PICTURES_PER_READ, PageImage

_MIB: Final = 1024 * 1024
MAX_PICTURE_REFS: Final = 5_000
"""Most references one document carries; pictures past it are left out."""
MAX_PICTURE_BYTES: Final = 16 * _MIB
MAX_PICTURE_PIXELS: Final = 80_000_000
MAX_PICTURE_BATCH_BYTES: Final = 64 * _MIB

_MEDIA_PART: Final = re.compile(r"(?:ppt|word)/media/[^/]+")
_PNG_HEAD: Final = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
_PNG_SIGNATURE: Final = _PNG_HEAD[:8]
_JPEG_SIGNATURE: Final = b"\xff\xd8\xff"
_SIDE_MAX: Final = 2**31 - 1
# A PNG states its size in its first 24 bytes. A JPEG states it in its first frame header, which
# sits after the EXIF and colour-profile segments: 256 KiB reaches it in any ordinary photo.
_SNIFF_BYTES: Final = 32
_JPEG_HEAD_BYTES: Final = 256 * 1024
_MEDIA_TYPES: Final = {"png": "image/png", "jpeg": "image/jpeg"}
# What `zipfile` raises for a directory it cannot read (as in `detect`): not a zip, a name
# flagged UTF-8 that is not, a truncated file, an entry asking for a newer ZIP version.
_OPEN_ERRORS: Final = (zipfile.BadZipFile, ValueError, EOFError, NotImplementedError)
# And for one member: a bad header, offset or CRC, a stream that ends early, an absurd size
# field, an encrypted member, an unknown method, a corrupt deflate stream.
_READ_ERRORS: Final = (zipfile.BadZipFile, EOFError, OverflowError, ValueError, *ZIP_READ_ERRORS)


def media_part_names(names: Iterable[str]) -> tuple[str, ...]:
    """The package's media parts in the order that numbers them: `ppt/media/*` of a deck or
    `word/media/*` of a Word file, sorted by member name. A picture's `PictureRef.media` is its
    1-based place in this tuple. Give it the zip directory's names (`ZipFile.namelist()`)."""
    return tuple(sorted({name for name in names if _MEDIA_PART.fullmatch(name)}))


def picture_facts(head: bytes) -> tuple[PictureFormat, int, int]:
    """A picture's format by its signature, and the pixel size its header declares (0, 0 when
    the header gives none). Nothing is decoded; `head` may be only the start of the file."""
    kind: PictureFormat
    if head.startswith(_PNG_SIGNATURE):
        kind, size = "png", png_size(head) if head.startswith(_PNG_HEAD) else None
    elif head.startswith(_JPEG_SIGNATURE):
        kind, size = "jpeg", jpeg_size(head)
    else:
        return "other", 0, 0
    if size is None or min(size) < 1 or max(size) > _SIDE_MAX:
        return kind, 0, 0
    return kind, size[0], size[1]


@dataclass(frozen=True, slots=True)
class PictureUse:
    """One place an extractor saw a picture: the media part's member name and where it sits.

    `member` is a string from the file: it stays inside the extractor's process and out of
    reprs, and only its ordinal goes into the `PictureRef`.
    """

    member: str = field(repr=False)
    after: int
    page: int | None = None
    box: Box | None = None
    extent: tuple[int, int] | None = None


def collect_pictures(payload: bytes, uses: Iterable[PictureUse]) -> tuple[PictureRef, ...]:
    """One reference per media part, at its first use and in the order the uses came.

    Later uses of the same part only raise its `uses` (slides of a deck, places in a Word file).
    Never raises: a use that names no media part, or a part whose first bytes cannot be read,
    is left out.
    """
    seen = [use for use in uses if use.after >= 0 and (use.page is None or use.page >= 1)]
    if not seen:
        return ()
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except _OPEN_ERRORS:
        return ()
    with archive:
        return _collect(archive, seen)


def _collect(archive: zipfile.ZipFile, uses: Sequence[PictureUse]) -> tuple[PictureRef, ...]:
    ids = {name: n for n, name in enumerate(media_part_names(archive.namelist()), start=1)}
    first: dict[int, PictureRef] = {}
    where: dict[int, list[int | None]] = {}
    unreadable: set[int] = set()
    for use in uses:
        media = ids.get(use.member)
        if media is None or media in unreadable:
            continue
        if media in first:
            where[media].append(use.page)
            continue
        if len(first) >= MAX_PICTURE_REFS:
            continue
        head = _head(archive, use.member)
        if head is None:
            unreadable.add(media)
            continue
        kind, width, height = picture_facts(head)
        box, extent = use.box, use.extent
        first[media] = PictureRef(
            media=media,
            after=use.after,
            page=use.page,
            width=width,
            height=height,
            size_bytes=archive.getinfo(use.member).file_size,
            format=kind,
            box=box if box is not None and box.page == use.page else None,
            extent=extent if extent is not None and min(extent) >= 1 else None,
        )
        where[media] = [use.page]
    return tuple(replace(ref, uses=_uses(where[media])) for media, ref in first.items())


def _uses(pages: Sequence[int | None]) -> int:
    """Slides for a deck (a logo twice on one slide is one slide), places for a Word file."""
    slides = {page for page in pages if page is not None}
    return len(slides) if slides else len(pages)


def _head(archive: zipfile.ZipFile, name: str) -> bytes | None:
    """The first bytes of a member, enough to tell its format and size; None if unreadable."""
    try:
        with archive.open(name) as member:
            head = member.read(_SNIFF_BYTES)
            if head.startswith(_JPEG_SIGNATURE):
                head += member.read(_JPEG_HEAD_BYTES - len(head))
    except _READ_ERRORS:
        return None
    return head


class OfficePictureReader:
    """The bytes of a package's media parts, by ordinal. For the parser child.

    Caps: at most 16 pictures a call, each at most 16 MiB (inflated at most that far: the
    declared size is not trusted) and 80,000,000 pixels by its header, and 64 MiB a call. Only
    PNG and JPEG, told by signature. The bytes are returned as they are in the package.
    """

    def read(self, payload: bytes, ids: Sequence[int]) -> tuple[PageImage, ...]:
        """One `PageImage` per id, in the order asked, with `page` set to the id."""
        if len(ids) > MAX_PICTURES_PER_READ:
            raise IngestionError(FailureReason.TOO_LARGE, "picture_count_cap")
        try:
            archive = zipfile.ZipFile(io.BytesIO(payload))
        except _OPEN_ERRORS:
            raise IngestionError(FailureReason.CORRUPT, "picture_package_invalid") from None
        images: list[PageImage] = []
        total = 0
        with archive:
            names = media_part_names(archive.namelist())
            for media in ids:
                if not 1 <= media <= len(names):
                    raise IngestionError(FailureReason.EXTRACTION_FAILED, "picture_missing")
                data = _part(archive, names[media - 1])
                total += len(data)
                if total > MAX_PICTURE_BATCH_BYTES:
                    raise IngestionError(FailureReason.TOO_LARGE, "picture_batch_cap")
                images.append(_image(media, data))
        return tuple(images)


def _part(archive: zipfile.ZipFile, name: str) -> bytes:
    try:
        with archive.open(name) as member:
            data = member.read(MAX_PICTURE_BYTES + 1)
    except _READ_ERRORS as error:
        raise zip_read_failure(error, "picture_unreadable") from None
    if len(data) > MAX_PICTURE_BYTES:
        raise IngestionError(FailureReason.TOO_LARGE, "picture_byte_cap")
    return data


def _image(media: int, data: bytes) -> PageImage:
    kind, width, height = picture_facts(data)
    if kind == "other":
        raise IngestionError(FailureReason.UNSUPPORTED_TYPE, "picture_format")
    if not width:
        raise IngestionError(FailureReason.CORRUPT, "picture_header")
    if width * height > MAX_PICTURE_PIXELS:
        raise IngestionError(FailureReason.TOO_LARGE, "picture_pixel_cap")
    return PageImage(
        page=media, data=data, width=width, height=height, media_type=_MEDIA_TYPES[kind]
    )
