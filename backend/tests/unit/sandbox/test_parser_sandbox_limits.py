"""The parser sandbox's limits: a page-sized deadline, a memory cap, recycling and a pool.

Real children run the probe extractor. A parse that must outlast a deadline waits on a socket
the test writes to; the write is driven by the parent's own poll loop, never by a sleep.
"""

from __future__ import annotations

import logging
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from utinix.lens.api import (
    DocumentMeta,
    ExtractorRegistry,
    FailureReason,
    IngestionDeps,
    IngestionError,
    IngestionJob,
    JobState,
    ingest_object,
)
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.pulse import METRICS
from utinix_server import parser_sandbox
from utinix_server.parser_child import is_allocator_failure
from utinix_server.parser_sandbox import (
    SandboxedExtractor,
    SandboxLimits,
    deadline_seconds,
    rss_bytes,
)

META = DocumentMeta(title="", media_type="text/plain")
Boxes = Callable[..., SandboxedExtractor]


def _text(box: SandboxedExtractor, payload: bytes) -> str:
    return box.parse(payload, META).blocks[0].text


def _failure(box: SandboxedExtractor, payload: bytes) -> tuple[FailureReason, str]:
    with pytest.raises(IngestionError) as info:
        box.parse(payload, META)
    return info.value.reason, info.value.detail_code


@pytest.mark.parametrize(
    ("pages", "expected"), [(0, 60.0), (10, 90.0), (240, 780.0), (280, 780.0), (None, 300.0)]
)
def test_deadline_seconds(pages: int | None, expected: float) -> None:
    assert deadline_seconds(pages, SandboxLimits()) == expected


def test_pages_frame_extends_the_deadline(boxes: Boxes, monkeypatch: pytest.MonkeyPatch) -> None:
    box = boxes(base_seconds=0.2, per_page_seconds=0.5, cap_seconds=5.0, poll_seconds=0.05)
    assert _text(box, b"echo:warm") == "warm"  # the child's start-up is not on the clock
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(5)
        released: list[bool] = []
        sent = time.monotonic()

        def release_late(_pid: int) -> None:  # the parent calls this every poll slice
            if not released and time.monotonic() - sent > 0.6:  # base 0.2 s is long gone
                released.append(True)
                conn, _ = listener.accept()
                with conn:
                    conn.sendall(b"go")

        monkeypatch.setattr(parser_sandbox, "rss_bytes", release_late)
        assert _text(box, b"slow:%d" % listener.getsockname()[1]).isdigit()
    assert released  # it outlived base_seconds: 3 pages gave it 0.2 + 3 x 0.5 s


@pytest.mark.skipif(sys.platform != "linux", reason="memory cap polls /proc (Linux only)")
def test_memory_blowup_is_memory_cap_and_pool_recovers(
    boxes: Boxes, popens: list[subprocess.Popen[bytes]]
) -> None:
    box = boxes(memory_bytes=200 * 1024**2, cap_seconds=30.0, base_seconds=30.0)
    assert _failure(box, b"hog") == (FailureReason.TOO_LARGE, "parse_memory_cap")
    assert popens[0].poll() is not None
    assert _text(box, b"echo:x") == "x"


def test_rss_is_none_without_proc(tmp_path: Path) -> None:
    assert rss_bytes(4242, proc_root=tmp_path) is None
    (tmp_path / "4242").mkdir()
    (tmp_path / "4242" / "status").write_text("Name:\tpython\nVmRSS:\t    2048 kB\n")
    assert rss_bytes(4242, proc_root=tmp_path) == 2048 * 1024


def test_child_recycled_after_k_parses(boxes: Boxes, popens: list[subprocess.Popen[bytes]]) -> None:
    box = boxes(recycle_after=2)
    a1, a2, b = (_text(box, b"pid") for _ in range(3))
    assert a1 == a2 != b
    assert popens[0].returncode == 0  # closed, not killed


def test_pool_serves_two_parses_at_once(boxes: Boxes) -> None:
    box = boxes(pool_size=2, base_seconds=10.0, cap_seconds=10.0)
    with socket.create_server(("127.0.0.1", 0)) as listener, ThreadPoolExecutor(2) as pool:
        listener.settimeout(10)
        payload = b"slow:%d" % listener.getsockname()[1]
        parses = [pool.submit(_text, box, payload) for _ in range(2)]
        conns = [listener.accept()[0] for _ in range(2)]  # both children are mid-parse at once
        for conn in conns:
            with conn:
                conn.sendall(b"go")
        pids = {parse.result(timeout=10) for parse in parses}
    assert len(pids) == 2


def test_child_that_died_while_idle_is_replaced(
    boxes: Boxes, popens: list[subprocess.Popen[bytes]]
) -> None:
    box = boxes()
    pid = _text(box, b"pid")
    popens[0].kill()  # the OOM killer or an operator, between two documents
    popens[0].wait()
    assert _text(box, b"pid") != pid


@pytest.mark.skipif(sys.platform == "win32", reason="os.fork and process groups are POSIX only")
def test_forked_grandchild_does_not_stall_the_timeout(
    boxes: Boxes, popens: list[subprocess.Popen[bytes]]
) -> None:
    box = boxes(base_seconds=1.0, cap_seconds=1.0)
    assert _text(box, b"echo:warm") == "warm"
    reader = next(t for t in threading.enumerate() if t.name == f"parser-reply-{popens[0].pid}")
    started = time.monotonic()
    assert _failure(box, b"fork") == (FailureReason.EXTRACTION_FAILED, "parse_timeout")
    assert time.monotonic() - started < 5
    reader.join(timeout=5)  # end of stream only once the grandchild holding the pipe is dead
    assert not reader.is_alive()


def _restarts(cause: str) -> float:
    return (
        METRICS.registry.get_sample_value("utinix_lens_sandbox_restarts_total", {"cause": cause})
        or 0.0
    )


def test_sandbox_timeout_counts_restart(boxes: Boxes) -> None:
    box = boxes(base_seconds=0.3, per_page_seconds=0.0, cap_seconds=0.5, poll_seconds=0.05)
    before = _restarts("timeout")
    assert _failure(box, b"block") == (FailureReason.EXTRACTION_FAILED, "parse_timeout")
    assert _restarts("timeout") == before + 1


def test_memory_cap_counts_restart(boxes: Boxes, monkeypatch: pytest.MonkeyPatch) -> None:

    def huge(_pid: int) -> int:
        return 10**12

    monkeypatch.setattr(parser_sandbox, "rss_bytes", huge)
    box = boxes(memory_bytes=1, poll_seconds=0.05)
    before = _restarts("memory_cap")
    assert _failure(box, b"block") == (FailureReason.TOO_LARGE, "parse_memory_cap")
    assert _restarts("memory_cap") == before + 1


async def test_memory_cap_quarantines_the_document_as_too_large(
    boxes: Boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Downstream, the cap is a typed, terminal Lens failure like every other sandbox outcome."""

    def huge(_pid: int) -> int:
        return 10**12

    monkeypatch.setattr(parser_sandbox, "rss_bytes", huge)
    chunks = FakeChunkStore()
    deps = IngestionDeps(
        objects=FakeObjectStore({"o1": b"block"}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=chunks,
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=ExtractorRegistry((boxes(memory_bytes=1, poll_seconds=0.05),)),
    )
    job = IngestionJob(job_id="j1", collection_id="c1", object_ref="o1", filename="a.txt")
    await deps.jobs.create(job, idempotency_key="k-cap")
    result = await ingest_object(deps, job)
    assert result.state is JobState.QUARANTINED
    assert result.failure is not None
    assert (result.failure.reason, result.failure.detail_code, result.failure.retryable) == (
        FailureReason.TOO_LARGE,
        "parse_memory_cap",
        False,
    )
    assert chunks.writes == []


@pytest.mark.parametrize(("payload", "cause"), [(b"crash", "crashed"), (b"invalid", "bad_reply")])
def test_crash_and_bad_reply_count_restarts(boxes: Boxes, payload: bytes, cause: str) -> None:
    box = boxes()
    before = _restarts(cause)
    _failure(box, payload)
    assert _restarts(cause) == before + 1


def test_recycle_counts_restart_and_a_typed_failure_does_not(boxes: Boxes) -> None:
    box = boxes(recycle_after=2)
    before = {cause: _restarts(cause) for cause in ("recycle", "timeout", "crashed", "bad_reply")}
    _failure(box, b"typed")  # the child answered: it stays, nothing is counted
    _text(box, b"echo:a")
    _text(box, b"echo:b")  # the second success of two (typed does not count) recycles
    after = {cause: _restarts(cause) for cause in before}
    assert after["recycle"] == before["recycle"] + 1
    assert {k: v for k, v in after.items() if k != "recycle"} == {
        k: v for k, v in before.items() if k != "recycle"
    }


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_DATA is Linux only")
def test_sandbox_hard_memory_cap_stops_a_burst(boxes: Boxes) -> None:
    """600 MiB reserved but never touched: only a hard limit refuses it; the VmRSS poll cannot."""
    box = boxes(memory_bytes=200 * 1024**2, cap_seconds=30.0, base_seconds=30.0)
    assert _failure(box, b"burst") == (FailureReason.TOO_LARGE, "parse_memory_cap")
    assert _text(box, b"echo:ok") == "ok"  # a fresh child serves the next file


@pytest.mark.parametrize(
    ("error", "is_memory"),
    [
        (MemoryError(), True),
        (OSError(12, "Cannot allocate memory"), True),
        (RuntimeError("DefaultCPUAllocator: can't allocate memory"), True),
        (RuntimeError("std::bad_alloc"), True),
        (ValueError("cannot allocate a table without a header"), False),
        (OSError(2, "No such file"), False),
    ],
)
def test_only_allocator_failures_count_as_memory(error: BaseException, is_memory: bool) -> None:
    assert is_allocator_failure(error) is is_memory


def test_parent_failure_mid_request_kills_the_child(
    boxes: Boxes, popens: list[subprocess.Popen[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    box = boxes(poll_seconds=0.05, base_seconds=10.0, cap_seconds=10.0)
    assert _text(box, b"echo:warm") == "warm"

    def broken(_pid: int) -> int | None:
        raise MemoryError

    with monkeypatch.context() as patch:
        patch.setattr(parser_sandbox, "rss_bytes", broken)
        with pytest.raises(MemoryError):
            box.parse(b"block", META)  # the child is mid-request when the poll fails
    assert popens[0].poll() is not None  # never reused with a reply still owed
    assert _text(box, b"echo:next") == "next"
    assert len(popens) == 2  # a fresh child, no stale reply


def test_child_output_logging_and_warnings_are_silenced(
    boxes: Boxes, capfd: pytest.CaptureFixture[str]
) -> None:
    box = boxes()
    assert _text(box, b"chatter") == f"0 {logging.CRITICAL}"  # no warning was shown or logged
    out, err = capfd.readouterr()
    assert "CHATTERMARKER" not in out + err
