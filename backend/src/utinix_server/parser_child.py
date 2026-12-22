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

import importlib
import json
import logging
import os
import sys
from typing import IO, cast

from utinix.lens.api import (
    DocumentMeta,
    ExtractorPort,
    FailureReason,
    IngestionError,
    PageCounter,
    document_to_wire,
    failure_to_wire,
)

_NO_LIMIT = 2**32 - 1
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


def _load(hello: bytes) -> ExtractorPort:
    spec = json.loads(hello)
    sys.path[:0] = spec["sys_path"]
    module, _, name = str(spec["factory"]).partition(":")
    factory = getattr(importlib.import_module(module), name)
    return cast("ExtractorPort", factory(**spec["kwargs"]))


def _serve(extractor: ExtractorPort, requests: IO[bytes], replies: IO[bytes]) -> None:
    while (request := read_frame(requests, _NO_LIMIT)) is not None:
        payload = read_frame(requests, _NO_LIMIT)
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
    logging.disable(logging.CRITICAL)
    requests = sys.stdin.buffer
    try:
        extractor = _load(read_frame(requests, _NO_LIMIT) or b"{}")
    except Exception:  # noqa: BLE001 - reported to the parent as init_failed, which it raises
        write_frame(replies, encode({"type": "init_failed"}))
        return
    write_frame(replies, encode({"type": "ready"}))
    _serve(extractor, requests, replies)


if __name__ == "__main__":
    main()
