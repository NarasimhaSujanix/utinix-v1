"""The clamd client's TCP framing (INSTREAM, VERSION) against an in-process clamd stand-in."""

from __future__ import annotations

import asyncio
import struct
from collections.abc import AsyncIterator

import pytest

from utinix.vault.fakes import EICAR
from utinix.vault.internal.scanning import ClamdScanner
from utinix.vault.ports import ScannerUnavailableError

pytestmark = pytest.mark.integration


class FakeClamd:
    """Enough of clamd's TCP protocol to check our framing: VERSION and INSTREAM."""

    def __init__(self, answer: bytes) -> None:
        self.answer = answer
        self.received = b""

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        command = await reader.readuntil(b"\0")
        if command == b"zVERSION\0":
            writer.write(b"ClamAV 1.4.1/27512/Sun Dec 20 09:00:00 2026\0")
        elif command == b"zINSTREAM\0":
            while (size := struct.unpack(">I", await reader.readexactly(4))[0]) > 0:
                self.received += await reader.readexactly(size)
            writer.write(self.answer)
        await writer.drain()
        writer.close()


@pytest.fixture
async def clamd() -> AsyncIterator[tuple[FakeClamd, int]]:
    fake = FakeClamd(b"stream: OK\0")
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    yield fake, port
    server.close()
    await server.wait_closed()


async def test_clamd_client_streams_in_chunks_and_reads_the_verdict(
    clamd: tuple[FakeClamd, int],
) -> None:
    fake, port = clamd
    scanner = ClamdScanner("127.0.0.1", port)
    data = bytes(range(256)) * 600  # several 64 KiB chunks
    result = await scanner.scan(data)
    assert (result.clean, result.engine, fake.received == data) == (
        True,
        "clamav:1.4.1/27512",
        True,
    )
    fake.answer = b"stream: Eicar-Test-Signature FOUND\0"
    found = await scanner.scan(EICAR)
    assert (found.clean, found.reason) == (False, "malware")
    fake.answer = b"INSTREAM size limit exceeded. ERROR\0"
    assert (await scanner.scan(b"big")).reason == "too_large"


async def test_clamd_unreachable_is_an_outage() -> None:
    with pytest.raises(ScannerUnavailableError):
        await ClamdScanner("127.0.0.1", 9, timeout=2).scan(b"x")
