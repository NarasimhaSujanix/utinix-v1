"""Pictures embedded in PPTX and DOCX files, taken out of the package in a sandboxed child."""

from __future__ import annotations

import io
import json
import subprocess
from collections.abc import Iterator, Sequence
from typing import Any

import pytest
from pptx import Presentation
from pptx.util import Inches

from tests.unit.lens.picture_builder import GIF, jpeg_bytes, package, png_bytes
from tests.unit.sandbox.support import BACKEND_DIR
from utinix.lens.api import (
    MAX_PICTURES_PER_READ,
    PPTX_MEDIA_TYPE,
    DocumentMeta,
    FailureReason,
    IngestionError,
    PictureReadPort,
    office_picture_reader,
    pptx_extractor,
)
from utinix.lens.fakes import FakeOcr
from utinix_server.parser_registry import PICTURE_READER, worker_ocr
from utinix_server.parser_sandbox import (
    SandboxedExtractor,
    SandboxedPictureReader,
    SandboxLimits,
    decode_picture,
    decode_sizes,
)

PROBE = "tests.unit.sandbox.probes:probe_picture_reader"
BAD_REPLY = (FailureReason.EXTRACTION_FAILED, "parser_bad_reply")
PNG = png_bytes(40, 30)
JPEG = jpeg_bytes(64, 48, padding=5_000)
DECK = package(
    {
        "[Content_Types].xml": b"<Types/>",
        "ppt/media/image1.png": PNG,
        "ppt/media/image2.jpeg": JPEG,
        "ppt/media/image3.gif": GIF,
    }
)


def _reader(factory: str = PICTURE_READER, **limits: Any) -> SandboxedPictureReader:
    values: dict[str, Any] = {"base_seconds": 30.0, **limits}
    return SandboxedPictureReader(
        factory, limits=SandboxLimits(**values), sys_path=(str(BACKEND_DIR),)
    )


@pytest.fixture
def reader(popens: list[subprocess.Popen[bytes]]) -> Iterator[SandboxedPictureReader]:
    box = _reader()
    yield box
    box.close()


async def _outcome(
    box: SandboxedPictureReader, payload: bytes, ids: Sequence[int]
) -> tuple[FailureReason, str]:
    with pytest.raises(IngestionError) as caught:
        await box.read(payload, ids)
    return caught.value.reason, caught.value.detail_code


async def test_the_bytes_come_back_as_they_are_in_the_package(
    reader: SandboxedPictureReader,
) -> None:
    assert isinstance(reader, PictureReadPort)
    images = await reader.read(DECK, [2, 1])
    assert [(i.page, i.width, i.height, i.media_type) for i in images] == [
        (2, 64, 48, "image/jpeg"),
        (1, 40, 30, "image/png"),
    ]
    assert [i.data for i in images] == [JPEG, PNG]
    assert images == office_picture_reader().read(DECK, [2, 1])
    assert await reader.read(DECK, []) == ()


async def test_the_reader_finds_what_the_sandboxed_extractor_numbered(
    reader: SandboxedPictureReader,
) -> None:
    other = png_bytes(20, 10, shade=7)
    deck = Presentation()
    for title, picture in (("Feeder map", PNG), ("Tariff table", other), ("Feeder map again", PNG)):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        title_shape = slide.shapes.title
        assert title_shape is not None
        title_shape.text = title
        slide.shapes.add_picture(io.BytesIO(picture), Inches(1), Inches(2), Inches(4), Inches(3))
    out = io.BytesIO()
    deck.save(out)
    payload, meta = out.getvalue(), DocumentMeta(title="", media_type=PPTX_MEDIA_TYPE)
    extractor = SandboxedExtractor(
        "utinix.lens.api:pptx_extractor",
        frozenset({PPTX_MEDIA_TYPE}),
        name="pptx",
        limits=SandboxLimits(base_seconds=30.0),
        sys_path=(str(BACKEND_DIR),),
    )
    try:
        document = extractor.parse(payload, meta)  # the references cross the wire
    finally:
        extractor.close()
    assert document.pictures == pptx_extractor().parse(payload, meta).pictures
    assert [(p.media, p.page, p.after, p.uses) for p in document.pictures] == [
        (1, 1, 1, 2),
        (2, 2, 2, 1),
    ]
    images = await reader.read(payload, [p.media for p in document.pictures])
    assert [i.data for i in images] == [PNG, other]


async def test_a_typed_failure_keeps_the_child(
    reader: SandboxedPictureReader, popens: list[subprocess.Popen[bytes]]
) -> None:
    too_many = [1] * (MAX_PICTURES_PER_READ + 1)
    assert await _outcome(reader, DECK, [1, 4]) == (
        FailureReason.EXTRACTION_FAILED,
        "picture_missing",
    )
    assert await _outcome(reader, DECK, [3]) == (FailureReason.UNSUPPORTED_TYPE, "picture_format")
    assert await _outcome(reader, DECK, too_many) == (FailureReason.TOO_LARGE, "picture_count_cap")
    assert await _outcome(reader, b"not a zip", [1]) == (
        FailureReason.CORRUPT,
        "picture_package_invalid",
    )
    assert [i.data for i in await reader.read(DECK, [1])] == [PNG]
    assert len(popens) == 1


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        (b"other_id", "parser_bad_reply"),
        (b"fewer", "parser_bad_reply"),
        (b"other_size", "parser_bad_reply"),
        (b"not_image", "parser_bad_reply"),
        (b"jpeg_other_size", "parser_bad_reply"),
        (b"jpeg_no_frame", "parser_bad_reply"),
        (b"png_called_jpeg", "parser_bad_reply"),
        (b"other_type", "parser_bad_reply"),
        (b"crash", "parser_crashed"),
        (b"plain", "parser_error"),
    ],
)
async def test_a_child_that_answers_wrongly_is_typed_and_the_next_batch_works(
    payload: bytes, detail: str
) -> None:
    box = _reader(PROBE)
    try:
        assert await _outcome(box, payload, [1, 2]) == (FailureReason.EXTRACTION_FAILED, detail)
        images = await box.read(b"fine", [1, 2])
        assert [(i.page, i.media_type) for i in images] == [(1, "image/png"), (2, "image/jpeg")]
    finally:
        box.close()


async def test_a_child_that_hangs_is_killed_at_the_deadline() -> None:
    box = _reader(PROBE, base_seconds=2.0, per_page_seconds=0.0, cap_seconds=2.0)
    try:
        assert (await _outcome(box, b"block", [1]))[1] == "parse_timeout"
    finally:
        box.close()


async def test_a_payload_over_the_cap_never_reaches_a_child(
    popens: list[subprocess.Popen[bytes]],
) -> None:
    box = _reader(payload_bytes=len(DECK) - 1)
    try:
        assert await _outcome(box, DECK, [1]) == (FailureReason.TOO_LARGE, "byte_cap_exceeded")
        assert popens == []
    finally:
        box.close()


@pytest.mark.parametrize(
    "reply",
    [
        b"",
        b"{}",
        b'{"type":"images"}',
        b'{"type":"images","images":{}}',
        b'{"type":"images","images":[[1,10,10]]}',  # no media type
        b'{"type":"images","images":[[1,10,10,"image/gif"]]}',
        b'{"type":"images","images":[[1,10,10,"IMAGE/PNG"]]}',
        b'{"type":"images","images":[[1,10,10,5]]}',
        b'{"type":"images","images":[[1,10,10,null]]}',
        b'{"type":"images","images":[[1,10,10,["image/png"]]]}',
        b'{"type":"images","images":[[1,10,10,"image/png","more"]]}',
        b'{"type":"images","images":[[1,10,0,"image/png"]]}',
        b'{"type":"images","images":[[true,10,10,"image/png"]]}',
        b'{"type":"images","images":[[1,10.5,10,"image/png"]]}',
        b'{"type":"images","images":[[2,10,10,"image/png"]]}',  # another id than asked
        b'{"type":"images","images":[]}',
        b'{"type":"images","images":[[1,10,10,"image/png"],[1,10,10,"image/png"]]}',
        b'{"type":"images","images":[[1,10,10,"image/png"]],"more":1}',
    ],
)
def test_malformed_typed_sizes_are_a_bad_reply_that_quotes_nothing(reply: bytes) -> None:
    with pytest.raises(IngestionError) as caught:
        decode_sizes(reply, [1], typed=True)
    assert (caught.value.reason, caught.value.detail_code) == BAD_REPLY
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_typed_sizes_are_read_and_a_page_renderer_may_not_send_them() -> None:
    reply = json.dumps(
        {"type": "images", "images": [[3, 10, 20, "image/jpeg"], [1, 4, 5, "image/png"]]}
    ).encode()
    assert decode_sizes(reply, [3, 1], typed=True) == (
        (3, 10, 20, "image/jpeg"),
        (1, 4, 5, "image/png"),
    )
    with pytest.raises(IngestionError) as caught:
        decode_sizes(reply, [3, 1])
    assert (caught.value.reason, caught.value.detail_code) == BAD_REPLY


def test_a_typed_failure_in_place_of_sizes_is_returned() -> None:
    reply = b'{"type":"failure","failure":{"reason":"too_large","detail_code":"picture_byte_cap"}}'
    failure = decode_sizes(reply, [1], typed=True)
    assert isinstance(failure, IngestionError)
    assert (failure.reason, failure.detail_code) == (FailureReason.TOO_LARGE, "picture_byte_cap")


def test_a_jpeg_must_state_the_size_that_was_announced() -> None:
    image = decode_picture(JPEG, 7, 64, 48, "image/jpeg")
    assert (image.page, image.width, image.height, image.media_type) == (7, 64, 48, "image/jpeg")
    assert image.data == JPEG
    assert decode_picture(PNG, 7, 40, 30, "image/png").media_type == "image/png"
    for data, width, height, media_type in (
        (JPEG, 48, 64, "image/jpeg"),  # the sides swapped
        (JPEG, 65, 48, "image/jpeg"),
        (JPEG, 2**70, 48, "image/jpeg"),
        (JPEG[2:], 64, 48, "image/jpeg"),  # no start-of-image marker
        (JPEG[:20], 64, 48, "image/jpeg"),  # cut before the frame header
        (PNG, 40, 30, "image/jpeg"),
        (JPEG, 64, 48, "image/png"),
        (JPEG, 64, 48, "image/gif"),
        (b"", 64, 48, "image/jpeg"),
    ):
        with pytest.raises(IngestionError) as caught:
            decode_picture(data, 7, width, height, media_type)
        assert (caught.value.reason, caught.value.detail_code) == BAD_REPLY


def test_the_worker_bundle_carries_a_picture_reader_that_starts_no_child(
    popens: list[subprocess.Popen[bytes]],
) -> None:
    bundle = worker_ocr({}, FakeOcr())
    assert isinstance(bundle.picture_reader, SandboxedPictureReader)
    assert isinstance(bundle.picture_reader, PictureReadPort)
    assert bundle.deps.renderer is bundle.renderer
    bundle.close()
    assert popens == []
