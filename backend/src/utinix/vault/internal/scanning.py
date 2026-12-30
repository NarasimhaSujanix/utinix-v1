"""The upload scan job (ADR 0014): every object waits in quarantine until ClamAV has seen it.

`ClamdScanner` talks to `clamd` over TCP with its INSTREAM command (no new dependency):
`zINSTREAM\\0`, then chunks of `<4-byte big-endian length><bytes>`, then a zero length. clamd
answers `stream: OK`, `stream: <signature> FOUND`, or an error line.

`scan_pending` runs as `utinix_worker` with the `scanner` context role: it reads each pending
object, records `clean` (copied to its bucket) or `blocked` (stays in quarantine, with the
reason), and stops at the first scanner outage so nothing is judged without a scan.
Logs carry counts and reason codes only, never names or content (I-1).

Owner: Vault (Indra).
"""

from __future__ import annotations

import asyncio
import logging
import re
import struct
from typing import Final

from utinix.vault.ports import (
    CleanBucket,
    OwnerKind,
    PendingObject,
    ScannerStore,
    ScannerUnavailableError,
    ScanResult,
    VirusScanner,
)

_log = logging.getLogger("utinix.vault.scan")

CHUNK: Final = 64 * 1024
_FOUND = re.compile(r"^stream: (.+) FOUND$")
_VERSION = re.compile(r"^ClamAV ([0-9.]+)/([0-9]+)/")

# Where a clean object goes, by what owns it. A personal upload not yet attached to anything
# (POST /api/v1/uploads: no owner, PER) is a user's file; anything else is a knowledge document.
BUCKET_FOR: Final[dict[OwnerKind | None, CleanBucket]] = {
    "message": "ut-user-files",
    "project": "ut-user-files",
    "user_space": "ut-user-files",  # Utinix Files: a person's own file space
    "artifact": "ut-artifacts",
    "export": "ut-artifacts",
}


class ClamdScanner:
    def __init__(self, host: str, port: int = 3310, timeout: float = 120.0) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout

    async def _ask(self, command: bytes, data: bytes | None = None) -> str:
        try:
            async with asyncio.timeout(self._timeout):
                reader, writer = await asyncio.open_connection(self._host, self._port)
                try:
                    writer.write(b"z" + command + b"\0")
                    if data is not None:
                        for start in range(0, len(data), CHUNK):
                            part = data[start : start + CHUNK]
                            writer.write(struct.pack(">I", len(part)) + part)
                            await writer.drain()
                        writer.write(struct.pack(">I", 0))
                    await writer.drain()
                    answer = await reader.readuntil(b"\0")
                finally:
                    writer.close()
                    await writer.wait_closed()
        except (OSError, TimeoutError, asyncio.IncompleteReadError) as failure:
            raise ScannerUnavailableError("virus scanner unavailable") from failure
        return answer.rstrip(b"\0").decode("utf-8", "replace").strip()

    async def engine(self) -> str:
        found = _VERSION.match(await self._ask(b"VERSION"))
        return f"clamav:{found[1]}/{found[2]}" if found else "clamav:unknown"

    async def scan(self, data: bytes) -> ScanResult:
        engine = await self.engine()
        answer = await self._ask(b"INSTREAM", data)
        if answer == "stream: OK":
            return ScanResult(clean=True, engine=engine)
        if _FOUND.match(answer):
            return ScanResult(clean=False, engine=engine, reason="malware")
        if "size limit" in answer:
            return ScanResult(clean=False, engine=engine, reason="too_large")
        raise ScannerUnavailableError("virus scanner returned an error")


def clean_bucket(waiting: PendingObject) -> CleanBucket:
    """The bucket a clean object moves to."""
    if waiting.owner_kind is None and waiting.privacy_class == "PER":
        return "ut-user-files"
    return BUCKET_FOR.get(waiting.owner_kind, "ut-documents")


async def scan_pending(
    store: ScannerStore, scanner: VirusScanner, limit: int = 50
) -> tuple[int, int]:
    """Scan up to `limit` pending objects. Returns (clean, blocked)."""
    clean = blocked = 0
    for waiting in await store.pending(limit):
        data = await store.get_for_scan(waiting.id)
        result = await scanner.scan(data)  # an outage propagates: nothing is judged unscanned
        if result.clean:
            await store.record_verdict(
                waiting.id, "clean", move_to=clean_bucket(waiting), engine=result.engine
            )
            clean += 1
        else:
            await store.record_verdict(
                waiting.id, "blocked", move_to="ut-documents", engine=result.engine,
                reason=result.reason or "malware",
            )  # fmt: skip
            blocked += 1
            _log.warning("vault.scan.blocked", extra={"utinix.reason": result.reason})
    if clean or blocked:
        _log.info("vault.scan.done", extra={"utinix.clean": clean, "utinix.blocked": blocked})
    return clean, blocked
