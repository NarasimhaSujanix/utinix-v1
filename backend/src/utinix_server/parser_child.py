"""The parser child: ``python -I -m utinix_server.parser_child``. Owner: Bedrock (Lourdu Raju).

Started only by ``parser_sandbox``. It opens hostile files, so it holds no secrets (its
environment is an allowlist) and says nothing but JSON frames: a 4-byte big-endian length,
then the bytes. Its original stdout carries the frames; fd 1 is pointed at stderr, which the
parent sends to DEVNULL, so a library's stray print can neither corrupt a reply nor leak
document text (I-1). Every failure leaves as a `FailureReason` and a slug, never a message.
An extractor that is a `PageCounter` first sends ``{"type": "pages", "count": n}``, from which
the parent sets the parse's deadline.
"""

from __future__ import annotations

import ctypes
import importlib
import json
import logging
import os
import signal
import sys
from typing import IO, Final, cast

from utinix.lens.api import (
    DocumentMeta,
    ExtractorPort,
    FailureReason,
    IngestionError,
    PageCounter,
    document_to_wire,
    failure_to_wire,
)

MAX_FRAME: Final = 2**32 - 1  # a frame's length is four bytes
_PR_SET_PDEATHSIG: Final = 1
# Docling logs only a content hash and its constant stream name, but even routine INFO stays
# here. Logging is off in the child as a whole; these levels hold should that ever change.
_QUIET_LOGGERS: Final = ("docling", "docling_core", "docling_parse", "docling_ibm_models")
_PARSER_ERROR = IngestionError(FailureReason.EXTRACTION_FAILED, "parser_error")


def encode(obj: object) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode()


def write_frame(stream: IO[bytes], body: bytes) -> None:
    stream.write(len(body).to_bytes(4, "big") + body)
    stream.flush()


def read_frame(stream: IO[bytes], limit: int) -> bytes | None:
    """One frame, or None at a clean end of stream. A truncated or oversized frame raises."""
    head = stream.read(4)
    if not head:
        return None
    size = int.from_bytes(head, "big") if len(head) == 4 else -1
    if not 0 <= size <= limit:
        msg = "bad frame length"
        raise ValueError(msg)
    body = stream.read(size)
    if len(body) != size:
        msg = "truncated frame"
        raise ValueError(msg)
    return body


def _die_with_parent() -> None:
    """Linux: the kernel SIGKILLs this child when the parent thread that started it ends.

    So a worker that dies hard (SIGKILL, the OOM killer) leaves no parser running. The worker
    starts children from its executor threads, which live as long as it does; were one to end,
    its child dies and the next parse replaces it as crashed. A worker that died before this
    call cannot strand the child either: its stdin reaches end of stream and the child leaves.
    Other OSes (the Windows dev machine) have no such call; there end of stream is the only
    signal, noticed between parses.
    """
    if sys.platform != "linux":
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL) != 0:
        raise OSError(ctypes.get_errno(), "prctl")


def _quiet_logging() -> None:
    logging.disable(logging.CRITICAL)
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _load(hello: bytes) -> ExtractorPort:
    spec = json.loads(hello)
    sys.path[:0] = spec["sys_path"]
    module, _, name = str(spec["factory"]).partition(":")
    factory = getattr(importlib.import_module(module), name)
    return cast("ExtractorPort", factory(**spec["kwargs"]))


def _serve(extractor: ExtractorPort, requests: IO[bytes], replies: IO[bytes]) -> None:
    while (request := read_frame(requests, MAX_FRAME)) is not None:
        payload = read_frame(requests, MAX_FRAME)
        if payload is None:
            return
        meta = DocumentMeta(title="", media_type=str(json.loads(request)["media_type"]))
        try:
            if isinstance(extractor, PageCounter):
                pages = extractor.count_pages(payload, meta)
                write_frame(replies, encode({"type": "pages", "count": pages}))
            document = document_to_wire(extractor.parse(payload, meta))
            reply = encode({"type": "document", "document": document})
        except IngestionError as error:
            reply = encode({"type": "failure", "failure": failure_to_wire(error)})
        except Exception:  # noqa: BLE001 - converted to a typed failure; its message may hold text
            reply = encode({"type": "failure", "failure": failure_to_wire(_PARSER_ERROR)})
        write_frame(replies, reply)


def main() -> None:
    replies = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    _quiet_logging()
    requests = sys.stdin.buffer
    try:
        _die_with_parent()
        extractor = _load(read_frame(requests, MAX_FRAME) or b"{}")
    except Exception:  # noqa: BLE001 - reported to the parent as init_failed, which it raises
        write_frame(replies, encode({"type": "init_failed"}))
        return
    write_frame(replies, encode({"type": "ready"}))
    _serve(extractor, requests, replies)


if __name__ == "__main__":
    main()
