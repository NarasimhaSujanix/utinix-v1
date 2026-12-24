"""PDF pages as pictures: PDFium renders, the hand-written encoder writes a valid PNG."""

from __future__ import annotations

import struct
import zlib

import pytest

from utinix.lens.api import FailureReason, IngestionError, PageRenderPort, pdf_page_renderer
from utinix.lens.internal.extractors.pdf_render import (
    MAX_PAGES_PER_CALL,
    MAX_PIXELS,
    MAX_SIDE,
    MIN_SCALE,
    encode_png,
)
from utinix.lens.internal.intake import PNG_MEDIA_TYPE

from .pdf_builder import minimal_pdf


def _decode(png: bytes) -> tuple[int, int, int, bytes]:
    """Width, height, colour type and the unfiltered pixel rows of a PNG, checking every CRC."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    chunks: list[tuple[bytes, bytes]] = []
    while offset < len(png):
        (length,) = struct.unpack(">I", png[offset : offset + 4])
        kind = png[offset + 4 : offset + 8]
        data = png[offset + 8 : offset + 8 + length]
        (crc,) = struct.unpack(">I", png[offset + 8 + length : offset + 12 + length])
        assert crc == zlib.crc32(kind + data) & 0xFFFFFFFF
        chunks.append((kind, data))
        offset += 12 + length
    assert [kind for kind, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
    width, height, depth, colour, *_ = struct.unpack(">IIBBBBB", chunks[0][1])
    assert depth == 8
    raw = zlib.decompress(chunks[1][1])
    step = width * {0: 1, 2: 3}[colour] + 1  # a filter byte, then the row
    assert len(raw) == step * height
    rows = [raw[y * step : (y + 1) * step] for y in range(height)]
    assert all(row[0] == 0 for row in rows)  # filter type 0 on every row
    return width, height, colour, b"".join(row[1:] for row in rows)


def test_a_page_renders_to_a_valid_greyscale_png() -> None:
    renderer = pdf_page_renderer()
    assert isinstance(renderer, PageRenderPort)
    (image,) = renderer.render(minimal_pdf(["Security deposit"]), [1], dpi=144)
    assert (image.page, image.media_type) == (1, PNG_MEDIA_TYPE)
    assert (image.width, image.height) == (400, 400)  # a 200 pt page at twice 72 dpi
    width, height, colour, pixels = _decode(image.data)
    assert (width, height, colour) == (400, 400, 0)
    assert len(pixels) == 400 * 400
    assert min(pixels) < 128 < max(pixels)  # ink on paper: the text was drawn


def test_pages_come_back_in_the_order_asked() -> None:
    images = pdf_page_renderer().render(minimal_pdf(["one", "two", "three"]), [3, 1], dpi=72)
    assert [image.page for image in images] == [3, 1]


def test_an_enormous_page_is_scaled_down_to_the_pixel_cap() -> None:
    a0 = minimal_pdf(["x"], mediabox=(0, 0, 2384, 3370))  # 62 megapixels at the 200 dpi asked
    (image,) = pdf_page_renderer().render(a0, [1], dpi=200)
    assert MAX_PIXELS * 0.99 < image.width * image.height <= MAX_PIXELS
    assert image.width / 2384 == pytest.approx(image.height / 3370, rel=1e-3)  # one scale
    assert image.width / 2384 >= MIN_SCALE  # scaled down, and still at or above 72 dpi


@pytest.mark.parametrize(
    ("mediabox", "dpi"),
    [
        ((0, 0, 2002, 2000), 144),  # just over the pixel cap: rounding up must not put it back
        ((0, 0, 667, 6001), 144),  # just over the side cap
        ((0, 0, 10, 10_000), 600),  # under the pixel cap, far over the side cap
        ((0, 0, 10_000, 10), 600),
        ((0, 0, 1, 12_000), 600),  # fits at 72 dpi exactly, and at nothing above it
    ],
)
def test_a_page_is_rendered_within_the_pixel_cap_and_the_side_cap(
    mediabox: tuple[int, int, int, int], dpi: int
) -> None:
    (image,) = pdf_page_renderer().render(minimal_pdf(["x"], mediabox=mediabox), [1], dpi=dpi)
    longest, pixels = max(image.width, image.height), image.width * image.height
    assert pixels <= MAX_PIXELS
    assert longest <= MAX_SIDE
    assert longest > MAX_SIDE * 0.9 or pixels > MAX_PIXELS * 0.9  # to a cap, and no further
    assert image.width >= mediabox[2] * MIN_SCALE  # never below the floor
    assert image.height >= mediabox[3] * MIN_SCALE
    width, height, _, rows = _decode(image.data)
    assert (width, height, len(rows)) == (image.width, image.height, pixels)


@pytest.mark.parametrize("mediabox", [(0, 0, 3999, 4001), (0, 0, 4000, 4000), (0, 0, 12_000, 1333)])
@pytest.mark.parametrize("dpi", [72, 200])
def test_a_page_that_fits_the_caps_at_72_dpi_is_rendered_at_72_dpi_whatever_was_asked(
    mediabox: tuple[int, int, int, int], dpi: int
) -> None:
    # The scale worked out for 3999 x 4001 is a hair over 1 and rounds up past the cap: the
    # step down from it must stop at the floor, not go past it and refuse a page that fits.
    (image,) = pdf_page_renderer().render(minimal_pdf(["x"], mediabox=mediabox), [1], dpi=dpi)
    assert (image.width, image.height) == (mediabox[2], mediabox[3])


@pytest.mark.parametrize(
    "mediabox",
    [
        (0, 0, 14_400, 14_400),  # a 200 inch square "page": 7 megapixels over at 72 dpi
        (0, 0, 4003, 3999),  # just over the pixel cap at 72 dpi
        (0, 0, 1334, 12_001),  # just over the side cap
        (0, 0, 10, 100_000),  # under the pixel cap, far over the side cap
        (0, 0, 100_000, 10),
        (0, 0, 1, 7_200_000),  # 100,000 inches long
        (0, 0, 7_200_000, 1),
    ],
)
@pytest.mark.parametrize("dpi", [72, 200, 600])
def test_a_page_that_fits_the_caps_only_below_72_dpi_is_refused(
    mediabox: tuple[int, int, int, int], dpi: int
) -> None:
    # Rendered smaller it would be a picture no reader reads, and the page would pass for a
    # blank one.
    with pytest.raises(IngestionError) as caught:
        pdf_page_renderer().render(minimal_pdf(["x"], mediabox=mediabox), [1], dpi=dpi)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.TOO_LARGE,
        "pdf_page_too_large",
    )


@pytest.mark.parametrize("mediabox", [(0, 0, 1, 300), (0, 0, 300, 1), (0, 0, 1, 1)])
def test_a_page_one_point_wide_or_high_renders_to_a_valid_png(
    mediabox: tuple[int, int, int, int],
) -> None:
    (image,) = pdf_page_renderer().render(minimal_pdf(["x"], mediabox=mediabox), [1], dpi=72)
    assert (image.width, image.height) == (mediabox[2], mediabox[3])
    width, height, colour, pixels = _decode(image.data)
    assert (width, height, colour) == (image.width, image.height, 0)
    assert len(pixels) == image.width * image.height


@pytest.mark.parametrize("pages", [[0], [2], [-1]])
def test_a_page_that_does_not_exist_is_a_typed_failure(pages: list[int]) -> None:
    with pytest.raises(IngestionError) as caught:
        pdf_page_renderer().render(minimal_pdf(["only page"]), pages, dpi=72)
    assert caught.value.detail_code == "render_page_missing"


def test_a_file_pdfium_cannot_open_is_corrupt_with_no_library_text() -> None:
    with pytest.raises(IngestionError) as caught:
        pdf_page_renderer().render(b"%PDF-1.7 not really a pdf", [1], dpi=72)
    assert caught.value.reason is FailureReason.CORRUPT
    assert caught.value.detail_code == "pdf_open_failed"
    assert caught.value.__cause__ is None  # PDFium's own message is dropped (I-1)


def test_one_call_renders_a_bounded_number_of_pages() -> None:
    with pytest.raises(IngestionError) as caught:
        pdf_page_renderer().render(minimal_pdf(["x"]), [1] * (MAX_PAGES_PER_CALL + 1), dpi=72)
    assert (caught.value.reason, caught.value.detail_code) == (
        FailureReason.TOO_LARGE,
        "render_batch_too_large",
    )


@pytest.mark.parametrize("dpi", [10, 5000])
def test_dpi_outside_the_supported_range_is_a_programming_error(dpi: int) -> None:
    with pytest.raises(ValueError, match="dpi"):
        pdf_page_renderer().render(minimal_pdf(["x"]), [1], dpi=dpi)


def test_the_encoder_drops_row_padding_and_round_trips_rgb() -> None:
    # 2x2 RGB with one padding byte after each 6-byte row (stride 7), as a bitmap may have.
    rows = bytes([255, 0, 0, 0, 255, 0, 99]) + bytes([0, 0, 255, 255, 255, 255, 99])
    width, height, colour, pixels = _decode(encode_png(rows, 2, 2, 3, 7))
    assert (width, height, colour) == (2, 2, 2)
    assert pixels == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255])


def test_the_encoder_writes_a_one_pixel_wide_image_from_padded_rows() -> None:
    # 1x5 greyscale, stride 4 as PDFium pads it; the last row carries no padding.
    rows = b"".join(bytes([value, 99, 99, 99]) for value in (10, 20, 30, 40)) + bytes([50])
    width, height, colour, pixels = _decode(encode_png(rows, 1, 5, 1, 4))
    assert (width, height, colour) == (1, 5, 0)
    assert pixels == bytes([10, 20, 30, 40, 50])


def test_the_encoder_writes_a_one_pixel_high_image() -> None:
    row = bytes(range(200))
    assert _decode(encode_png(row, 200, 1, 1, 200)) == (200, 1, 0, row)
    assert _decode(encode_png(row[:3], 1, 1, 3, 3)) == (1, 1, 2, row[:3])


@pytest.mark.parametrize(
    "args",
    [
        (b"\x00" * 4, 2, 2, 4, 8),  # four channels: not written
        (b"\x00" * 4, 0, 2, 1, 2),
        (b"\x00" * 4, 2, 2, 1, 1),  # a stride shorter than a row
        (b"\x00" * 3, 2, 2, 1, 2),  # a buffer shorter than the image
    ],
)
def test_the_encoder_refuses_a_layout_it_cannot_write(
    args: tuple[bytes, int, int, int, int],
) -> None:
    with pytest.raises(ValueError, match="png"):
        encode_png(*args)
