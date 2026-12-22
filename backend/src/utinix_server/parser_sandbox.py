"""Heavy parsers run in a child interpreter, so a crash, a hang or a blow-up costs one parse.

`SandboxedExtractor` is an `ExtractorPort` whose `parse` runs the real extractor in
``python -I -m utinix_server.parser_child``: a fresh interpreter (no fork state), an allowlisted
environment (no database URL, no keys), stderr to DEVNULL (I-1). The child's replies are
untrusted JSON, decoded by Lens's wire codec against the parent's own seed, so the child's
title is ignored and it may not claim an outage. Every outcome is typed:

- the extractor's `IngestionError` comes back as itself; any other error is ``parser_error``;
- no reply by the deadline: the child is killed, ``parse_timeout`` (not terminal for routing);
- the child died: ``parser_crashed``; a malformed or oversized reply: ``parser_bad_reply``;
- the child cannot start or load its extractor: `ExtractorUnavailable` (retried as an outage).

A killed child is replaced lazily on the next parse. Windows and Linux differ only in how the
kill lands (``TerminateProcess`` versus ``SIGKILL``); no signals are sent or handled here.

Owner: Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import IO, Final, cast

from utinix.lens.api import (
    DocumentMeta,
    ExtractorUnavailable,
    FailureReason,
    IngestionError,
    ParsedDocument,
    WireError,
    document_from_wire,
    failure_from_wire,
)
from utinix_server.parser_child import encode, read_frame, write_frame

CHILD_MODULE: Final = "utinix_server.parser_child"
_ENV_ALLOWLIST: Final = frozenset(
    {
        *("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT"),
        *("UTINIX_DOCLING_ARTIFACTS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"),
        *("OPENBLAS_NUM_THREADS", "TORCH_NUM_THREADS"),
    }
)
_READY: Final = encode({"type": "ready"})
_GRACE_SECONDS: Final = 5.0
_BAD_FRAME: Final = object()  # queued by the reader for a truncated or oversized frame


@dataclass(frozen=True, slots=True)
class SandboxLimits:
    base_seconds: float = 60.0
    per_page_seconds: float = 3.0
    cap_seconds: float = 900.0
    unpaged_seconds: float = 300.0
    memory_bytes: int = 3 * 1024**3
    payload_bytes: int = 64 * 1024**2
    recycle_after: int = 50
    pool_size: int = 1
    reply_bytes: int = 256 * 1024**2
    poll_seconds: float = 0.25


def child_environment(parent: Mapping[str, str]) -> dict[str, str]:
    """Only what a parser needs; never a secret. The child never reaches a model hub."""
    env = {key: value for key, value in parent.items() if key in _ENV_ALLOWLIST}
    env["HF_HUB_OFFLINE"] = "1"
    return env


def _failed(detail: str) -> IngestionError:
    return IngestionError(FailureReason.EXTRACTION_FAILED, detail)


def decode_reply(frame: bytes, seed: DocumentMeta) -> ParsedDocument | IngestionError:
    """A child's reply as a document or its typed failure; anything else is ``parser_bad_reply``.

    Catches every decode error at this boundary (JSON, Unicode, recursion depth, wire shape),
    not only `WireError`.
    """
    try:
        reply = json.loads(frame)
        if not isinstance(reply, dict) or len(cast("dict[str, object]", reply)) != 2:
            raise WireError("wire reply: wrong shape")
        body = cast("dict[str, object]", reply)
        if body.get("type") == "document" and "document" in body:
            return document_from_wire(body["document"], seed)
        if body.get("type") == "failure" and "failure" in body:
            return failure_from_wire(body["failure"])
        raise WireError("wire reply: unknown type")
    except (ValueError, RecursionError) as error:
        raise _failed("parser_bad_reply") from error


def _pump(stream: IO[bytes], frames: queue.Queue[object], limit: int) -> None:
    """Reader thread: every reply frame into the queue, then None at end of stream."""
    while True:
        try:
            frame = read_frame(stream, limit)
        except ValueError:
            frames.put(_BAD_FRAME)
            return
        except OSError:
            frame = None
        frames.put(frame)
        if frame is None:
            return


@dataclass(slots=True)
class _Child:
    proc: subprocess.Popen[bytes]
    frames: queue.Queue[object] = field(default_factory=queue.Queue[object])

    def send(self, *frames: bytes) -> None:
        for frame in frames:
            write_frame(cast("IO[bytes]", self.proc.stdin), frame)

    def next_frame(self, deadline: float, poll_seconds: float) -> object:
        """The next frame, None at end of stream; `TimeoutError` at the deadline."""
        while (left := deadline - time.monotonic()) > 0:
            with contextlib.suppress(queue.Empty):
                return self.frames.get(timeout=min(poll_seconds, left))
        raise TimeoutError

    def stop(self, *, graceful: bool) -> None:
        with contextlib.suppress(OSError):  # a dead child's pipe may already be broken
            cast("IO[bytes]", self.proc.stdin).close()
        if graceful:
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=_GRACE_SECONDS)
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        cast("IO[bytes]", self.proc.stdout).close()


class SandboxedExtractor:
    """An `ExtractorPort` that parses in a sandboxed child. One child, one parse at a time."""

    def __init__(  # noqa: PLR0913 - the plan fixes this signature; all but two are keywords
        self,
        factory: str,
        media_types: frozenset[str],
        *,
        name: str,
        limits: SandboxLimits = SandboxLimits(),  # frozen, so a shared default is safe
        factory_kwargs: Mapping[str, str] | None = None,
        sys_path: Sequence[str] = (),
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self._hello = encode(
            {"factory": factory, "kwargs": dict(factory_kwargs or {}), "sys_path": [*sys_path]}
        )
        self._media_types = media_types
        self._name = name
        self._limits = limits
        self._environ = environ
        self._lock = threading.Lock()
        self._child: _Child | None = None

    @property
    def media_types(self) -> frozenset[str]:
        return self._media_types

    @property
    def parser_name(self) -> str:
        return self._name

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        if len(payload) > self._limits.payload_bytes:
            raise IngestionError(FailureReason.TOO_LARGE, "byte_cap_exceeded")
        with self._lock:
            child = self._child or self._start()
            deadline = time.monotonic() + self._limits.cap_seconds
            try:
                child.send(encode({"media_type": meta.media_type}), payload)
                frame = child.next_frame(deadline, self._limits.poll_seconds)
            except TimeoutError:
                self._discard()
                raise _failed("parse_timeout") from None
            except OSError as error:  # the pipe broke: the child is gone
                self._discard()
                raise _failed("parser_crashed") from error
            if not isinstance(frame, bytes):
                self._discard()
                raise _failed("parser_crashed" if frame is None else "parser_bad_reply")
            try:
                outcome = decode_reply(frame, meta)
            except IngestionError:
                self._discard()
                raise
        if isinstance(outcome, IngestionError):
            raise outcome
        return outcome

    def close(self) -> None:
        with self._lock:
            if self._child is not None:
                self._child.stop(graceful=True)
                self._child = None

    def _start(self) -> _Child:
        env = child_environment(os.environ if self._environ is None else self._environ)
        try:
            proc = subprocess.Popen(  # noqa: S603 - fixed argv: this interpreter, a fixed module
                [sys.executable, "-I", "-m", CHILD_MODULE],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
            )
        except OSError as error:
            raise ExtractorUnavailable("parser_unavailable") from error
        child = _Child(proc)
        reader_args = (proc.stdout, child.frames, self._limits.reply_bytes)
        threading.Thread(target=_pump, args=reader_args, daemon=True).start()
        try:
            child.send(self._hello)
            ready = child.next_frame(
                time.monotonic() + self._limits.cap_seconds, self._limits.poll_seconds
            )
        except (OSError, TimeoutError):
            ready = None
        if ready != _READY:
            child.stop(graceful=False)
            raise ExtractorUnavailable("parser_unavailable")
        self._child = child
        return child

    def _discard(self) -> None:
        if self._child is not None:
            self._child.stop(graceful=False)
            self._child = None
