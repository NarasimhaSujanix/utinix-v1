"""Test-only probe extractor for the parser sandbox tests. Never import it from shipped code.

It runs inside the sandbox's child process. Each payload picks one behaviour (a result, a typed
failure, a plain error, a hang, a crash, an invalid result, stdout noise, a memory blow-up, a
forked grandchild, a parse that waits for the test's socket) that the parent must turn into a
typed outcome. Hangs block on a pipe nothing writes to, never on a sleep.
"""

from __future__ import annotations

import os
import socket
import sys
from dataclasses import replace

from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    FailureReason,
    IngestionError,
    ParsedDocument,
)

_PLANTED = "UTINIX_WORKER_DATABASE_URL"


def _block() -> str:
    read_end, _write_end = os.pipe()
    return os.read(read_end, 1).decode()  # nothing ever writes: blocks forever


class ProbeExtractor:
    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"text/plain"})

    def count_pages(self, payload: bytes, meta: DocumentMeta) -> int | None:
        return 3 if payload.startswith(b"slow:") else None

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:  # noqa: PLR0912 - one branch per probe behaviour
        page: int | None = None
        match payload:
            case b"typed":
                raise IngestionError(FailureReason.ENCRYPTED, "pdf_encrypted")
            case b"plain":
                msg = "probe plain error"
                raise RuntimeError(msg)
            case b"block":
                text = _block()
            case b"hog":
                hog = b"x" * 400 * 1024**2  # touched, so resident
                text = _block() + str(len(hog))
            case b"fork":  # the grandchild inherits the reply pipe; both block
                if sys.platform != "win32" and os.fork() == 0:
                    _block()
                text = _block()
            case b"crash":
                os._exit(3)
            case b"invalid":
                text, page = "x", -1  # Block does not validate; the parent's decoder must
            case b"noisy":
                print("warning", flush=True)  # noqa: T201 - the noise is what this probe tests
                text = "noisy"
            case b"env":
                seen = "present" if _PLANTED in os.environ else "absent"
                text = f"{seen} {os.environ.get('HF_HUB_OFFLINE', '')}"
            case b"pid":
                text = str(os.getpid())
            case _ if payload.startswith(b"slow:"):  # waits until the test writes to its socket
                with socket.create_connection(("127.0.0.1", int(payload[5:]))) as conn:
                    conn.recv(1)
                text = str(os.getpid())
            case _:
                text = payload.removeprefix(b"echo:").decode()
        block = Block(BlockKind.PARAGRAPH, text, page=page)
        return ParsedDocument(meta=replace(meta, title="child title"), blocks=(block,))


def probe_extractor() -> ProbeExtractor:
    return ProbeExtractor()


def hanging_extractor() -> ProbeExtractor:
    _block()  # start-up that never finishes
    return ProbeExtractor()
