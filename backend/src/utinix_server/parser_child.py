"""The parser child: ``python -I -m utinix_server.parser_child``. Owner: Bedrock (Lourdu Raju).

Started only by ``parser_sandbox``. It opens hostile files, so it holds no secrets (its
environment is an allowlist) and says nothing but JSON frames: a 4-byte big-endian length,
then the bytes. Its original stdout carries the frames; fd 1 is pointed at stderr, which the
parent sends to DEVNULL, so a library's stray print can neither corrupt a reply nor leak
document text (I-1). Every failure leaves as a `FailureReason` and a slug, never a message.
A page renderer (``PageRenderPort``) is served the same way: the request names the pages, and
the reply is a list of picture sizes and then one frame per PNG (raw bytes, not JSON).
A picture reader (`OfficePictureReader`) answers ``{"pictures": [3, 7, 9]}`` the same way for
the pictures embedded in a PPTX or DOCX: each size row also names the media type, and each
frame is the media part's own bytes, unchanged.
An extractor that is a `PageCounter` first sends ``{"type": "pages", "count": n}``, from which
the parent sets the parse's deadline.
"""

from __future__ import annotations

import ctypes
import errno
import importlib
import json
import logging
import os
import signal
import sys
import warnings
from typing import IO, Final, cast

if sys.platform == "linux":
    import resource  # POSIX only: Windows never imports it, and has no RLIMIT_DATA

from utinix.lens.api import (
    DocumentMeta,
    ExtractorPort,
    FailureReason,
    IngestionError,
    OfficePictureReader,
    PageCounter,
    PageRenderPort,
    document_to_wire,
    failure_to_wire,
)

MAX_FRAME: Final = 2**32 - 1  # a frame's length is four bytes
_PR_SET_PDEATHSIG: Final = 1
# Docling logs only a content hash and its constant stream name, but even routine INFO stays
# here. Logging is off in the child as a whole; these levels hold should that ever change.
_QUIET_LOGGERS: Final = ("docling", "docling_core", "docling_parse", "docling_ibm_models")
_PARSER_ERROR = IngestionError(FailureReason.EXTRACTION_FAILED, "parser_error")
_MEMORY_CAP = IngestionError(FailureReason.TOO_LARGE, "parse_memory_cap")
# What a native allocator says when it fails: glibc's ENOMEM text, torch's CPU allocator, C++.
_ALLOCATOR_MESSAGES: Final = (
    "can't allocate memory",
    "cannot allocate memory",
    "out of memory",
    "bad_alloc",
)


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


def limit_data_segment(cap: int) -> None:
    """Linux: a hard RLIMIT_DATA of `cap` bytes, set in this child before any parser loads.

    RLIMIT_AS is unusable (torch and glibc arenas reserve address space they never touch, so
    imports fail first). RLIMIT_DATA (Linux 4.7 and later) counts private writable memory, brk
    and anonymous mmap alike, which is what a parser allocates, including memory it commits
    but has not touched yet, so the parent's resident-size poll cannot miss a burst. The
    allocation fails inside the child (`MemoryError`, ENOMEM). Windows has no RLIMIT_DATA: there
    only the parent's poll applies and the cap is absent; ``cap <= 0`` also leaves it off.
    """
    if sys.platform != "linux" or cap <= 0:
        return
    resource.setrlimit(resource.RLIMIT_DATA, (cap, cap))


def is_allocator_failure(error: BaseException) -> bool:
    """Only an allocator's own failure is "memory": `MemoryError`, ENOMEM, or its native text.

    Any other message that merely mentions allocating ("cannot allocate a table") is a parse
    error, so a plain bug is not reported to the user as a too-large file.
    """
    if isinstance(error, MemoryError) or (
        isinstance(error, OSError) and error.errno == errno.ENOMEM
    ):
        return True
    message = str(error).lower()
    return any(marker in message for marker in _ALLOCATOR_MESSAGES)


def _quiet_logging() -> None:
    warnings.simplefilter("ignore")  # a library's warning is text on stderr, and may hold content
    logging.disable(logging.CRITICAL)
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


type _Handler = ExtractorPort | PageRenderPort | OfficePictureReader


def _load(spec: dict[str, object]) -> _Handler:
    sys.path[:0] = cast("list[str]", spec["sys_path"])
    module, _, name = str(spec["factory"]).partition(":")
    factory = getattr(importlib.import_module(module), name)
    return cast("_Handler", factory(**cast("dict[str, str]", spec["kwargs"])))


def _parse(
    extractor: ExtractorPort, payload: bytes, media_type: str, replies: IO[bytes]
) -> list[bytes]:
    meta = DocumentMeta(title="", media_type=media_type)
    if isinstance(extractor, PageCounter):
        pages = extractor.count_pages(payload, meta)
        write_frame(replies, encode({"type": "pages", "count": pages}))
    document = document_to_wire(extractor.parse(payload, meta))
    return [encode({"type": "document", "document": document})]


def _render(renderer: PageRenderPort, payload: bytes, request: dict[str, object]) -> list[bytes]:
    images = renderer.render(
        payload, cast("list[int]", request["render"]), dpi=cast("int", request["dpi"])
    )
    sizes = [[image.page, image.width, image.height] for image in images]
    return [encode({"type": "images", "images": sizes}), *(image.data for image in images)]


def _pictures(
    reader: OfficePictureReader, payload: bytes, request: dict[str, object]
) -> list[bytes]:
    images = reader.read(payload, cast("list[int]", request["pictures"]))
    sizes = [[image.page, image.width, image.height, image.media_type] for image in images]
    return [encode({"type": "images", "images": sizes}), *(image.data for image in images)]


def _serve(handler: _Handler, requests: IO[bytes], replies: IO[bytes]) -> None:
    while (request := read_frame(requests, MAX_FRAME)) is not None:
        payload = read_frame(requests, MAX_FRAME)
        if payload is None:
            return
        asked = cast("dict[str, object]", json.loads(request))
        try:
            # The replies are complete before the first is sent, so a failure on a later page
            # is one failure frame and never half an answer.
            if "render" in asked:
                frames = _render(cast("PageRenderPort", handler), payload, asked)
            elif "pictures" in asked:
                frames = _pictures(cast("OfficePictureReader", handler), payload, asked)
            else:
                media_type = str(asked["media_type"])
                frames = _parse(cast("ExtractorPort", handler), payload, media_type, replies)
        except IngestionError as error:
            frames = [encode({"type": "failure", "failure": failure_to_wire(error)})]
        except Exception as error:  # noqa: BLE001 - converted to a typed failure; its message may hold text
            failure = _MEMORY_CAP if is_allocator_failure(error) else _PARSER_ERROR
            frames = [encode({"type": "failure", "failure": failure_to_wire(failure)})]
        for frame in frames:
            write_frame(replies, frame)


def main() -> None:
    replies = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    _quiet_logging()
    requests = sys.stdin.buffer
    try:
        _die_with_parent()
        spec = json.loads(read_frame(requests, MAX_FRAME) or b"{}")
        limit_data_segment(int(spec.get("memory_bytes", 0)))
        handler = _load(spec)
    except Exception:  # noqa: BLE001 - reported to the parent as init_failed, which it raises
        write_frame(replies, encode({"type": "init_failed"}))
        return
    write_frame(replies, encode({"type": "ready"}))
    _serve(handler, requests, replies)


if __name__ == "__main__":
    main()
