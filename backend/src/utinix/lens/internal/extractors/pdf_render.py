"""PDF pages as pictures, for OCR: PDFium renders, a few lines of zlib write the PNG.

This is a parser. It opens a hostile file with a native library, so it runs where the other
PDF readers run: in the parser sandbox, never in the worker. It needs nothing but pypdfium2
(already a Lens dependency) and the standard library; the PNG is written by hand so that no
imaging library joins the process that reads untrusted bytes.

Bounds on hostile input: a page too large for the dpi asked (an A0 drawing at 200 dpi is 62
megapixels) is scaled down to `MAX_PIXELS` and to `MAX_SIDE` pixels a side, and one call
renders at most `MAX_PAGES_PER_CALL` pages, so the memory and time one request can claim are
fixed by this module and not by the file. Both caps are needed: a page a hundredth of a point
wide and 100,000 inches long is few pixels by area, and still millions of rows to render and
encode. The caps are applied to the size PDFium will allocate (each side rounded up), not to
the unrounded product.

The floor is `MIN_SCALE`: 72 dpi, one pixel per point. A page that does not fit the caps at
72 dpi (a 200-inch "page") is refused as `too_large`, never rendered smaller. Below 72 dpi
body text is a few pixels high and no reader reads it: every route would return nothing, and
the ladder would keep a page full of text as a blank page.

Every failure is a typed `IngestionError` whose message is a slug: PDFium's own error text,
which can quote the file, is dropped (I-1).
"""

# pypdfium2 ships no usable type information, so pyright strict cannot see through its API.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

import math
import struct
import zlib
from collections.abc import Sequence
from typing import Final

import pypdfium2 as pdfium

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.ports import PageImage

MAX_PIXELS: Final = 16_000_000
MAX_SIDE: Final = 12_000
"""Pixels on the longer side: an A0 drawing at 200 dpi is about 9,400."""
MIN_SCALE: Final = 1.0
"""Pixels per point below which a page is refused: 72 dpi, the least a reader can read."""
MAX_PAGES_PER_CALL: Final = 16
_POINTS_PER_INCH: Final = 72.0
_PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
_COLOUR_TYPE: Final = {1: 0, 3: 2}  # channels -> PNG colour type (greyscale, truecolour)
_ZLIB_LEVEL: Final = 3  # pages are sent once and discarded: speed over the last few percent
_SHRINK: Final = 0.999  # one step clears what rounding up adds; never below MIN_SCALE


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def encode_png(pixels: bytes, width: int, height: int, channels: int, stride: int) -> bytes:
    """8-bit greyscale (1 channel) or RGB (3 channels) rows as a PNG.

    `stride` is the bytes per row in `pixels`, which may include padding after the pixels.
    """
    row = width * channels
    if channels not in _COLOUR_TYPE or width < 1 or height < 1 or stride < row:
        raise ValueError("png: unsupported pixel layout")
    if len(pixels) < stride * (height - 1) + row:
        raise ValueError("png: pixel buffer is shorter than the image")
    view = memoryview(pixels)
    packer = zlib.compressobj(_ZLIB_LEVEL)
    parts: list[bytes] = []
    for y in range(height):
        start = y * stride
        parts.append(packer.compress(b"\x00"))  # filter type 0: the row as it is
        parts.append(packer.compress(view[start : start + row]))
    parts.append(packer.flush())
    header = struct.pack(">IIBBBBB", width, height, 8, _COLOUR_TYPE[channels], 0, 0, 0)
    return b"".join(
        (
            _PNG_SIGNATURE,
            _chunk(b"IHDR", header),
            _chunk(b"IDAT", b"".join(parts)),
            _chunk(b"IEND", b""),
        )
    )


def _scale(page: pdfium.PdfPage, dpi: int) -> float:
    """The render scale for `dpi`, lowered until the bitmap fits `MAX_SIDE` and `MAX_PIXELS`.

    The bitmap PDFium allocates is `ceil(points * scale)` on each side, so that is what is
    checked: a side of 0.01 points still renders one pixel wide. The last scale tried is
    `MIN_SCALE` itself, so a page that fits at 72 dpi is never refused by a step past it.
    """
    width, height = page.get_size()
    if not (math.isfinite(width) and math.isfinite(height)) or width <= 0 or height <= 0:
        raise IngestionError(FailureReason.CORRUPT, "pdf_page_size")
    scale = min(
        dpi / _POINTS_PER_INCH,
        MAX_SIDE / width,
        MAX_SIDE / height,
        math.sqrt(MAX_PIXELS / width / height),
    )
    while scale >= MIN_SCALE:
        across, down = math.ceil(width * scale), math.ceil(height * scale)
        if across <= MAX_SIDE and down <= MAX_SIDE and across * down <= MAX_PIXELS:
            return scale
        if scale == MIN_SCALE:
            break
        scale = max(scale * _SHRINK, MIN_SCALE)
    raise IngestionError(FailureReason.TOO_LARGE, "pdf_page_too_large")


def _render_page(page: pdfium.PdfPage, number: int, dpi: int) -> PageImage:
    bitmap = page.render(
        scale=_scale(page, dpi),  # pyright: ignore[reportArgumentType] - the stub says int; PDFium takes a float
        may_draw_forms=False,
        grayscale=True,
        rev_byteorder=True,
    )
    try:
        width, height = int(bitmap.width), int(bitmap.height)
        channels, stride = int(bitmap.n_channels), int(bitmap.stride)
        if channels != 1:
            raise IngestionError(FailureReason.EXTRACTION_FAILED, "pdf_render_layout")
        data = encode_png(bytes(bitmap.buffer), width, height, channels, stride)
    finally:
        bitmap.close()
    return PageImage(page=number, data=data, width=width, height=height)


class PdfiumPageRenderer:
    """`PageRenderPort` over PDFium. Greyscale: OCR reads shape, not colour, and a grey page is
    a third of the bytes to compress, send and hold."""

    def render(self, payload: bytes, pages: Sequence[int], *, dpi: int) -> tuple[PageImage, ...]:
        if len(pages) > MAX_PAGES_PER_CALL:
            raise IngestionError(FailureReason.TOO_LARGE, "render_batch_too_large")
        if not 72 <= dpi <= 600:
            raise ValueError("render: dpi is 72-600")
        try:
            document = pdfium.PdfDocument(payload)
        except pdfium.PdfiumError:
            raise IngestionError(FailureReason.CORRUPT, "pdf_open_failed") from None
        images: list[PageImage] = []
        try:
            count = len(document)
            for number in pages:
                if not 1 <= number <= count:
                    raise IngestionError(FailureReason.EXTRACTION_FAILED, "render_page_missing")
                page = document[number - 1]
                try:
                    images.append(_render_page(page, number, dpi))
                finally:
                    page.close()
        except pdfium.PdfiumError:
            raise IngestionError(FailureReason.CORRUPT, "pdf_render_failed") from None
        finally:
            document.close()
        return tuple(images)
