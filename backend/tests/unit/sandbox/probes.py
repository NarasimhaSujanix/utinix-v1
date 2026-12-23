"""Test-only probe extractor for the parser sandbox tests. Never import it from shipped code.

It runs inside the sandbox's child process. Each payload picks one behaviour (a result, a typed
failure, a plain error, a hang, a crash, an invalid result, stdout noise, a memory blow-up, a
forked grandchild, a parse that waits for the test's socket) that the parent must turn into a
typed outcome, or reports what the child sees (its environment, PATH, logging, death signal).
Hangs block on a pipe nothing writes to, never on a sleep.
"""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import socket
import sys
import warnings
from dataclasses import replace
from pathlib import Path

from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    FailureReason,
    IngestionError,
    ParsedDocument,
)

_PLANTED = "UTINIX_WORKER_DATABASE_URL"
_PR_GET_PDEATHSIG = 2


def _block() -> str:
    read_end, _write_end = os.pipe()
    return os.read(read_end, 1).decode()  # nothing ever writes: blocks forever


class ProbeExtractor:
    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"text/plain"})

    def count_pages(self, payload: bytes, meta: DocumentMeta) -> int | None:
        if payload == b"badcount":  # a corrupt file found while counting, before `parse`
            raise IngestionError(FailureReason.CORRUPT, "pdf_open_failed")
        return 3 if payload.startswith(b"slow:") else None

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:  # noqa: PLR0912, PLR0915 - one branch per probe behaviour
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
            case b"burst":  # 600 MiB reserved, never touched: resident size stays flat
                burst = bytearray(600 * 1024**2)
                text = _block() + str(len(burst))
            case b"chatter":  # a library's warning, log line and print must all go nowhere
                with warnings.catch_warnings(record=True) as seen:
                    warnings.warn("CHATTERMARKER", stacklevel=1)
                    logging.getLogger("lib").critical("CHATTERMARKER")
                    print("CHATTERMARKER", flush=True)  # noqa: T201 - the noise is the probe
                text = f"{len(seen)} {logging.root.manager.disable}"
            case b"crash":
                os._exit(3)
            case b"invalid":
                text, page = "x", -1  # Block does not validate; the parent's decoder must
            case b"noisy":
                print("warning", flush=True)  # noqa: T201 - the noise is what this probe tests
                text = "noisy"
            case b"env":
                seen = "present" if _PLANTED in os.environ else "absent"
                offline = (
                    os.environ.get(name, "") for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
                )
                text = " ".join((seen, *offline))
            case b"home":
                text = str(Path.home())
            case b"which":
                text = f"{shutil.which('soffice')} {shutil.which('libreoffice')}"
            case b"logging":
                docling = logging.getLogger("docling")
                text = f"{docling.level} {docling.isEnabledFor(logging.WARNING)}"
            case b"pdeathsig":
                signum = ctypes.c_int()
                ctypes.CDLL(None).prctl(_PR_GET_PDEATHSIG, ctypes.byref(signum))
                text = str(signum.value)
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
