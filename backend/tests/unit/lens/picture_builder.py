"""Builds tiny pictures and zip packages in memory for tests, so no binary fixture is committed."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from collections.abc import Mapping

GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,\x00\x00\x00\x00\x01\x00\x01\x00;"
)


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png_bytes(width: int, height: int, *, shade: int = 0) -> bytes:
    """A valid greyscale PNG of one shade; a different shade gives different bytes."""
    rows = b"".join(b"\x00" + bytes([shade]) * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )


def png_header(width: int, height: int) -> bytes:
    """Only a PNG's signature and IHDR: enough for a header reader, with any size claimed."""
    return b"\x89PNG\r\n\x1a\n" + _chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    )


def jpeg_bytes(width: int, height: int, *, padding: int = 0) -> bytes:
    """A JPEG's headers (JFIF, an optional comment of `padding` bytes, one frame header) with no
    scan data: what a header reader needs, and nothing decodes it here."""
    jfif = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    comment = b"\xff\xfe" + struct.pack(">H", 2 + padding) + b"\x00" * padding if padding else b""
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + jfif + comment + frame + b"\xff\xd9"


def package(parts: Mapping[str, bytes]) -> bytes:
    """A zip of the given members, in the given order."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return out.getvalue()


def swap_member(payload: bytes, name: str, data: bytes) -> bytes:
    """The same package with one member's bytes replaced."""
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        parts = {info.filename: archive.read(info.filename) for info in archive.infolist()}
    assert name in parts
    return package(parts | {name: data})


def corrupt_member(payload: bytes, name: str) -> bytes:
    """The same package with the start of one member's deflate stream overwritten."""
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        info = archive.getinfo(name)
    extra = int.from_bytes(payload[info.header_offset + 28 : info.header_offset + 30], "little")
    start = info.header_offset + 30 + len(name.encode()) + extra
    return payload[:start] + b"\xff" * 8 + payload[start + 8 :]
