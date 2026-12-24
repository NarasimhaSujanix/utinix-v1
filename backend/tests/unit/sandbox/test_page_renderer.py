"""PDF pages drawn in a sandboxed child, for OCR."""

from __future__ import annotations

import json
import struct
import subprocess
import zlib
from collections.abc import Iterator
from typing import Any

import pytest

from tests.unit.sandbox.support import BACKEND_DIR
from utinix.lens.api import FailureReason, IngestionError, pdf_page_renderer
from utinix_server.parser_registry import RENDERER
from utinix_server.parser_sandbox import (
    SandboxedPageRenderer,
    SandboxLimits,
    decode_picture,
    decode_sizes,
)

PROBE = "tests.unit.sandbox.probes:probe_renderer"
BAD_REPLY = (FailureReason.EXTRACTION_FAILED, "parser_bad_reply")


def _pdf(*sizes: tuple[int, int]) -> bytes:
    """A PDF of blank pages of the given sizes in points."""
    kids = " ".join(f"{n + 3} 0 R" for n in range(len(sizes)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(sizes)} >>",
        *(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] >>" for w, h in sizes),
    ]
    out, offsets = b"%PDF-1.4\n", list[int]()
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    table = "".join(f"{at:010} 00000 n \n" for at in offsets)
    size = len(objects) + 1
    return (
        out
        + (
            f"xref\n0 {size}\n0000000000 65535 f \n{table}trailer\n"
            f"<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF"
        ).encode()
    )


def _renderer(factory: str = RENDERER, **limits: Any) -> SandboxedPageRenderer:
    values: dict[str, Any] = {"base_seconds": 30.0, **limits}
    return SandboxedPageRenderer(
        factory, limits=SandboxLimits(**values), sys_path=(str(BACKEND_DIR),)
    )


@pytest.fixture
def renderer(popens: list[subprocess.Popen[bytes]]) -> Iterator[SandboxedPageRenderer]:
    box = _renderer()
    yield box
    box.close()


def _outcome(box: SandboxedPageRenderer, payload: bytes, pages: list[int]) -> tuple[Any, str]:
    with pytest.raises(IngestionError) as caught:
        box.render(payload, pages, dpi=72)
    return caught.value.reason, caught.value.detail_code


def test_the_child_draws_what_the_renderer_draws(renderer: SandboxedPageRenderer) -> None:
    payload = _pdf((200, 100), (50, 70), (30, 30))
    images = renderer.render(payload, [1, 2], dpi=144)
    assert [(i.page, i.width, i.height) for i in images] == [(1, 400, 200), (2, 100, 140)]
    assert images == pdf_page_renderer().render(payload, [1, 2], dpi=144)


def test_a_typed_failure_keeps_the_child(
    renderer: SandboxedPageRenderer, popens: list[subprocess.Popen[bytes]]
) -> None:
    payload = _pdf((50, 50))
    assert _outcome(renderer, b"not a pdf", [1]) == (FailureReason.CORRUPT, "pdf_open_failed")
    assert _outcome(renderer, payload, [1, 9])[1] == "render_page_missing"
    assert len(renderer.render(payload, [1], dpi=72)) == 1
    assert len(popens) == 1


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        (b"other_page", "parser_bad_reply"),
        (b"fewer", "parser_bad_reply"),
        (b"other_size", "parser_bad_reply"),
        (b"not_png", "parser_bad_reply"),
        (b"crash", "parser_crashed"),
        (b"plain", "parser_error"),
    ],
)
def test_a_child_that_answers_wrongly_is_typed_and_the_next_batch_works(
    payload: bytes, detail: str
) -> None:
    box = _renderer(PROBE)
    try:
        assert _outcome(box, payload, [1, 2]) == (FailureReason.EXTRACTION_FAILED, detail)
        assert [i.page for i in box.render(b"fine", [1, 2], dpi=72)] == [1, 2]
    finally:
        box.close()


def test_a_child_that_hangs_is_killed_at_the_deadline() -> None:
    box = _renderer(PROBE, base_seconds=2.0, per_page_seconds=0.0, cap_seconds=2.0)
    try:
        assert _outcome(box, b"block", [1])[1] == "parse_timeout"
    finally:
        box.close()


@pytest.mark.parametrize(
    "reply",
    [
        b"",
        b"[]",
        b"{}",
        b'{"type":"images"}',
        b'{"type":"images","images":{}}',
        b'{"type":"images","images":[[1,10]]}',
        b'{"type":"images","images":[[1,10,0]]}',
        b'{"type":"images","images":[[1,10,-4]]}',
        b'{"type":"images","images":[[true,10,10]]}',
        b'{"type":"images","images":[[1,10.5,10]]}',
        b'{"type":"images","images":[[2,10,10]]}',
        b'{"type":"images","images":[]}',
        b'{"type":"images","images":[[1,10,10]],"more":1}',
        b'{"type":"images","images":' + b"[" * 100_000,
    ],
)
def test_malformed_sizes_are_a_bad_reply_that_quotes_nothing(reply: bytes) -> None:
    with pytest.raises(IngestionError) as caught:
        decode_sizes(reply, [1])
    assert (caught.value.reason, caught.value.detail_code) == BAD_REPLY
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_sizes_are_read() -> None:
    reply = json.dumps({"type": "images", "images": [[3, 10, 20]]}).encode()
    assert decode_sizes(reply, [3]) == ((3, 10, 20),)


@pytest.mark.parametrize("side", [11, 2**31, 2**40, 2**70])
def test_a_picture_of_another_size_than_announced_is_refused(side: int) -> None:
    header = struct.pack(">IIBBBBB", 10, 10, 8, 0, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + header
    png += struct.pack(">I", zlib.crc32(b"IHDR" + header))
    assert decode_picture(png, 1, 10, 10).width == 10
    with pytest.raises(IngestionError):
        decode_picture(png, 1, side, 10)
