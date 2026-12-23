"""Heavy parsers run in a child interpreter, so a crash, a hang or a blow-up costs one parse.

`SandboxedExtractor` is an `ExtractorPort` whose `parse` runs the real extractor in
``python -I -m utinix_server.parser_child``: a fresh interpreter (no fork state), an allowlisted
environment (no database URL, no keys, no model hub, a PATH without LibreOffice), stderr to
DEVNULL (I-1). The child's replies are untrusted JSON, decoded by Lens's wire codec against
the parent's own seed, so the child's title is ignored and it may not claim an outage. Every
outcome is typed:

- the extractor's `IngestionError` comes back as itself; any other error is ``parser_error``;
- no reply by the deadline: the child is killed, ``parse_timeout`` (not terminal for routing);
- above the memory cap: ``TOO_LARGE parse_memory_cap`` and the child is killed. On Linux the
  child also holds a hard RLIMIT_DATA (an allocation past it fails in the child, which reports
  the cap) and the parent polls VmRSS each slice; Windows has only the poll;
- the child died: ``parser_crashed``; a malformed or oversized reply: ``parser_bad_reply``;
- the child cannot start or load its extractor: `ExtractorUnavailable` (retried as an outage).

The deadline starts at ``base_seconds`` and is reset from the page count the child sends first
when its extractor is a `PageCounter`. Up to ``pool_size`` children serve parses at once; each
is closed after ``recycle_after`` parses, and a killed or dead child is replaced lazily. On
POSIX a child leads its own process group and a kill takes the whole group, so a grandchild
cannot outlive it holding the reply pipe; on Windows only the child is killed. The reader
thread owns the reply stream, so stopping a child never waits for end of stream.

Owner: Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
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
from utinix.pulse import METRICS
from utinix_server.parser_child import MAX_FRAME, encode, read_frame, write_frame

CHILD_MODULE: Final = "utinix_server.parser_child"
_ENV_ALLOWLIST: Final = frozenset(
    {
        # The home folder: HOME on POSIX, USERPROFILE on Windows (Path.home() and Docling's
        # cache lookups fail without it, so the child could not start there).
        *("HOME", "USERPROFILE", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TEMP", "TMP"),
        "SYSTEMROOT",
        *("UTINIX_DOCLING_ARTIFACTS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"),
        *("OPENBLAS_NUM_THREADS", "TORCH_NUM_THREADS"),
    }
)
# Set, never inherited: nothing in the child may download a model at runtime.
_OFFLINE: Final = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
# The child's PATH: only this interpreter's folder. Docling's DOCX backend runs LibreOffice
# (`soffice`) when it finds one on PATH, and that process would escape the memory cap and the
# kill. The child is started by absolute path, so it needs nothing else from PATH.
_CHILD_PATH: Final = str(Path(sys.executable).parent)
# A sandbox failure that kills its child, and the restart cause it is counted under.
_RESTART_CAUSES: Final = {
    "parse_timeout": "timeout",
    "parse_memory_cap": "memory_cap",
    "parser_crashed": "crashed",
    "parser_bad_reply": "bad_reply",
}
_READY: Final = encode({"type": "ready"})
_GRACE_SECONDS: Final = 5.0
_BAD_FRAME: Final = object()  # queued by the reader for a truncated or oversized frame
_PROC: Final = Path("/proc")
_PAGES_PREFIX: Final = b'{"type":"pages",'
_PAGES_FRAME: Final = re.compile(rb'\{"type":"pages","count":(null|0|[1-9][0-9]{0,8})\}')


@dataclass(frozen=True, slots=True)
class SandboxLimits:
    """How far one parse may go. ``cap_seconds`` is 780 s, not the spec's 900 s, so a slow parse
    ends as ``parse_timeout`` inside the Lens job deadline (900 s) instead of as
    ``job_deadline``; the worker checks the relation at start-up (`worst_case_seconds`)."""

    base_seconds: float = 60.0
    per_page_seconds: float = 3.0
    cap_seconds: float = 780.0
    unpaged_seconds: float = 300.0
    memory_bytes: int = 3 * 1024**3
    payload_bytes: int = 64 * 1024**2
    recycle_after: int = 50
    pool_size: int = 1
    reply_bytes: int = 256 * 1024**2
    poll_seconds: float = 0.25
    init_seconds: float = 30.0

    def __post_init__(self) -> None:
        """Refuse limits that would disable the sandbox: raised when the worker starts."""
        seconds = (
            *(self.base_seconds, self.cap_seconds, self.unpaged_seconds),
            *(self.poll_seconds, self.init_seconds),
        )
        if not all(math.isfinite(s) and s > 0 for s in seconds):
            raise ValueError("sandbox limits: every timeout must be finite and positive")
        if not (math.isfinite(self.per_page_seconds) and self.per_page_seconds >= 0):
            raise ValueError("sandbox limits: per_page_seconds must be finite and not negative")
        if self.pool_size < 1 or self.recycle_after < 1:
            raise ValueError("sandbox limits: pool_size and recycle_after must be at least 1")
        frames = (self.payload_bytes, self.reply_bytes)
        if self.memory_bytes < 1 or not all(1 <= size <= MAX_FRAME for size in frames):
            raise ValueError("sandbox limits: byte caps must be positive and fit one frame")

    @property
    def worst_case_seconds(self) -> float:
        """The longest one `parse` call can take: a child's start-up, the capped parse, then a
        graceful stop when the child is recycled."""
        return self.init_seconds + self.cap_seconds + _GRACE_SECONDS


def deadline_seconds(pages: int | None, limits: SandboxLimits) -> float:
    """How long a parse of `pages` pages may run; ``unpaged_seconds`` when the count is unknown."""
    if pages is None:
        return min(limits.unpaged_seconds, limits.cap_seconds)
    return min(limits.base_seconds + limits.per_page_seconds * pages, limits.cap_seconds)


def rss_bytes(pid: int, proc_root: Path = _PROC) -> int | None:
    """A process's resident memory (VmRSS), or None without ``/proc`` (any OS but Linux)."""
    try:
        status = (proc_root / str(pid) / "status").read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, ProcessLookupError):
        return None
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    return None  # a zombie has no VmRSS line


class _MemoryCapError(Exception):
    """The child's resident memory went over ``memory_bytes``."""


def child_environment(parent: Mapping[str, str]) -> dict[str, str]:
    """Only what a parser needs; never a secret, a model hub or LibreOffice."""
    env = {key: value for key, value in parent.items() if key in _ENV_ALLOWLIST}
    return env | _OFFLINE | {"PATH": _CHILD_PATH}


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
    except (ValueError, RecursionError):
        bad_reply = _failed("parser_bad_reply")
    # Raised outside the handler, so neither __cause__ nor __context__ holds the reply (I-1).
    raise bad_reply from None


def _pages_deadline(frame: bytes, limits: SandboxLimits) -> float | None:
    """Seconds a pages frame allows, or None when `frame` is not one (so it is the reply)."""
    if not frame.startswith(_PAGES_PREFIX):
        return None
    if (match := _PAGES_FRAME.fullmatch(frame)) is None:
        raise _failed("parser_bad_reply")
    return deadline_seconds(None if match[1] == b"null" else int(match[1]), limits)


def _pump(stream: IO[bytes], frames: queue.Queue[object], limit: int) -> None:
    """Reader thread: every reply frame into the queue, then None at end of stream.

    It owns the stream and closes it on the way out, so `_Child.stop` never blocks on it.
    """
    with stream:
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


def _kill(proc: subprocess.Popen[bytes]) -> None:
    """Kill the child; on POSIX, its whole process group, grandchildren included."""
    if sys.platform == "win32":
        if proc.poll() is None:
            proc.kill()
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):  # the group is gone
            os.killpg(proc.pid, signal.SIGKILL)


@dataclass(slots=True)
class _Child:
    proc: subprocess.Popen[bytes]
    frames: queue.Queue[object] = field(default_factory=queue.Queue[object])
    parses: int = 0

    def alive(self) -> bool:
        """Still running, with nothing (an end of stream) left over from before."""
        return self.proc.poll() is None and self.frames.empty()

    def send(self, *frames: bytes) -> None:
        for frame in frames:
            write_frame(cast("IO[bytes]", self.proc.stdin), frame)

    def next_frame(self, deadline: float, poll_seconds: float, memory: int | None = None) -> object:
        """The next frame, None at end of stream; `TimeoutError` at the deadline.

        Between slices, `_MemoryCapError` once the child's resident memory exceeds `memory`.
        """
        while (left := deadline - time.monotonic()) > 0:
            with contextlib.suppress(queue.Empty):
                return self.frames.get(timeout=min(poll_seconds, left))
            if (
                memory is not None
                and (rss := rss_bytes(self.proc.pid)) is not None
                and rss > memory
            ):
                raise _MemoryCapError
        raise TimeoutError

    def stop(self, *, graceful: bool) -> None:
        with contextlib.suppress(OSError):  # a dead child's pipe may already be broken
            cast("IO[bytes]", self.proc.stdin).close()
        if graceful:
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=_GRACE_SECONDS)
        _kill(self.proc)
        self.proc.wait()


class SandboxedExtractor:
    """An `ExtractorPort` that parses in sandboxed children, up to ``pool_size`` at once."""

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
            {
                "factory": factory,
                "kwargs": dict(factory_kwargs or {}),
                "sys_path": [*sys_path],
                "memory_bytes": limits.memory_bytes,  # the child's own hard RLIMIT_DATA (Linux)
            }
        )
        self._media_types = media_types
        self._name = name
        self._limits = limits
        self._environ = environ
        # One entry per pool slot: an idle child, or None until a parse needs one (lazy fill).
        self._idle: queue.Queue[_Child | None] = queue.Queue()
        for _ in range(limits.pool_size):
            self._idle.put(None)

    @property
    def media_types(self) -> frozenset[str]:
        return self._media_types

    @property
    def parser_name(self) -> str:
        return self._name

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        if len(payload) > self._limits.payload_bytes:
            raise IngestionError(FailureReason.TOO_LARGE, "byte_cap_exceeded")
        child = self._idle.get()
        try:
            if child is not None and not child.alive():  # died while idle: not this document's
                METRICS.lens_sandbox_restart("crashed")
                child.stop(graceful=False)
                child = None
            child = child if child is not None else self._start()
            outcome = self._exchange(child, payload, meta)
            if isinstance(outcome, IngestionError) and outcome.detail_code == "parse_memory_cap":
                raise outcome  # an allocator that failed once is not trusted with another file
            child.parses += 1
            if child.parses >= self._limits.recycle_after:
                METRICS.lens_sandbox_restart("recycle")
                child.stop(graceful=True)
                child = None
        except BaseException as error:
            if child is not None:
                if isinstance(error, IngestionError) and error.detail_code in _RESTART_CAUSES:
                    METRICS.lens_sandbox_restart(_RESTART_CAUSES[error.detail_code])
                child.stop(graceful=False)
                child = None
            raise
        finally:
            self._idle.put(child)
        if isinstance(outcome, IngestionError):
            raise outcome
        return outcome

    def close(self) -> None:
        """Stop every child; a parse in flight finishes (or times out) first."""
        slots = [self._idle.get() for _ in range(self._limits.pool_size)]
        try:
            for child in slots:
                if child is not None:
                    child.stop(graceful=True)
        finally:
            for _ in slots:
                self._idle.put(None)

    def _exchange(
        self, child: _Child, payload: bytes, meta: DocumentMeta
    ) -> ParsedDocument | IngestionError:
        """One request and its reply. A sandbox failure raises; the caller then kills the child."""
        limits = self._limits
        start = time.monotonic()
        deadline = start + min(limits.base_seconds, limits.cap_seconds)
        try:
            child.send(encode({"media_type": meta.media_type}), payload)
            frame = child.next_frame(deadline, limits.poll_seconds, limits.memory_bytes)
            if isinstance(frame, bytes) and (allowed := _pages_deadline(frame, limits)) is not None:
                frame = child.next_frame(start + allowed, limits.poll_seconds, limits.memory_bytes)
        except TimeoutError:
            raise _failed("parse_timeout") from None
        except _MemoryCapError:
            raise IngestionError(FailureReason.TOO_LARGE, "parse_memory_cap") from None
        except OSError as error:  # the pipe broke: the child is gone
            raise _failed("parser_crashed") from error
        if not isinstance(frame, bytes):
            raise _failed("parser_crashed" if frame is None else "parser_bad_reply")
        return decode_reply(frame, meta)

    def _start(self) -> _Child:
        env = child_environment(os.environ if self._environ is None else self._environ)
        try:
            proc = subprocess.Popen(  # noqa: S603 - fixed argv: this interpreter, a fixed module
                [sys.executable, "-I", "-m", CHILD_MODULE],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
                start_new_session=sys.platform != "win32",  # its own group, killed as one
            )
        except OSError as error:
            raise ExtractorUnavailable("parser_unavailable") from error
        child = _Child(proc)
        reader_args = (proc.stdout, child.frames, self._limits.reply_bytes)
        name = f"parser-reply-{proc.pid}"
        threading.Thread(target=_pump, args=reader_args, name=name, daemon=True).start()
        try:
            child.send(self._hello)
            ready = child.next_frame(
                time.monotonic() + self._limits.init_seconds, self._limits.poll_seconds
            )
        except (OSError, TimeoutError):
            ready = None
        if ready != _READY:
            child.stop(graceful=ready is not None)  # init_failed: it leaves on its own
            raise ExtractorUnavailable("parser_unavailable")
        return child
