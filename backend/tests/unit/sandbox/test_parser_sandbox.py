"""The parser sandbox: a child interpreter per extractor, typed outcomes, an env allowlist.

Every test starts a real child (`python -I -m utinix_server.parser_child`) running the probe
extractor, so these run on Windows and Linux alike. Hangs block on a pipe, never on a sleep.
"""

from __future__ import annotations

import io
import math
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.unit.sandbox.support import make_sandbox
from utinix.lens.api import (
    BlockKind,
    DocumentMeta,
    ExtractorUnavailable,
    FailureReason,
    IngestionError,
)
from utinix_server import parser_sandbox
from utinix_server.parser_child import read_frame
from utinix_server.parser_sandbox import (
    SandboxedExtractor,
    SandboxLimits,
    child_environment,
    decode_reply,
)

META = DocumentMeta(title="", media_type="text/plain")
FAILED = FailureReason.EXTRACTION_FAILED


@pytest.fixture
def sandbox(popens: list[subprocess.Popen[bytes]]) -> Iterator[SandboxedExtractor]:
    box = make_sandbox()
    yield box
    box.close()


def _text(box: SandboxedExtractor, payload: bytes) -> str:
    return box.parse(payload, META).blocks[0].text


def _failure(box: SandboxedExtractor, payload: bytes) -> tuple[FailureReason, str]:
    with pytest.raises(IngestionError) as info:
        box.parse(payload, META)
    return info.value.reason, info.value.detail_code


def test_echo_round_trips(sandbox: SandboxedExtractor) -> None:
    document = sandbox.parse(b"echo:hello", META)
    assert [(b.kind, b.text) for b in document.blocks] == [(BlockKind.PARAGRAPH, "hello")]
    assert document.meta == META  # the child's title is ignored
    assert (sandbox.parser_name, sandbox.media_types) == ("probe", frozenset({"text/plain"}))


@pytest.mark.parametrize(
    ("payload", "outcome"),
    [
        (b"typed", (FailureReason.ENCRYPTED, "pdf_encrypted")),
        (b"plain", (FAILED, "parser_error")),
        (b"badcount", (FailureReason.CORRUPT, "pdf_open_failed")),  # raised by count_pages
    ],
)
def test_child_failures_keep_the_child(
    sandbox: SandboxedExtractor, payload: bytes, outcome: tuple[FailureReason, str]
) -> None:
    pid = _text(sandbox, b"pid")
    assert _failure(sandbox, payload) == outcome
    assert _text(sandbox, b"pid") == pid


@pytest.mark.parametrize(
    ("payload", "detail"),
    [(b"block", "parse_timeout"), (b"crash", "parser_crashed"), (b"invalid", "parser_bad_reply")],
)
def test_bad_child_is_replaced_and_sandbox_recovers(
    sandbox: SandboxedExtractor, popens: list[subprocess.Popen[bytes]], payload: bytes, detail: str
) -> None:
    pid = _text(sandbox, b"pid")
    assert _failure(sandbox, payload) == (FAILED, detail)
    assert popens[0].poll() is not None
    assert _text(sandbox, b"pid") != pid
    assert _text(sandbox, b"echo:x") == "x"


def test_oversized_reply_is_bad_reply_and_sandbox_recovers(
    popens: list[subprocess.Popen[bytes]],
) -> None:
    box = make_sandbox(reply_bytes=300)
    try:
        assert _failure(box, b"echo:" + b"y" * 400) == (FAILED, "parser_bad_reply")
        assert _text(box, b"echo:x") == "x"
    finally:
        box.close()


def test_child_stdout_noise_does_not_corrupt_reply(sandbox: SandboxedExtractor) -> None:
    assert _text(sandbox, b"noisy") == "noisy"
    assert _text(sandbox, b"echo:after") == "after"


def test_child_cannot_see_planted_secret(
    sandbox: SandboxedExtractor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UTINIX_WORKER_DATABASE_URL", "postgresql://planted")
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    assert _text(sandbox, b"env") == "absent 1 1"


def test_child_environment_is_allowlisted() -> None:
    parent = {"PATH": "/usr/bin", "OMP_NUM_THREADS": "2", "HF_HUB_OFFLINE": "0", "AWS_SECRET": "s"}
    assert child_environment(parent) == {
        "PATH": str(Path(sys.executable).parent),  # only the interpreter's own folder
        "OMP_NUM_THREADS": "2",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }


def test_child_environment_keeps_the_home_folder_on_every_os() -> None:
    parent = {"HOME": "/home/lens", "USERPROFILE": "C:\\Users\\lens", "AWS_SECRET": "s"}
    env = child_environment(parent)
    assert (env["HOME"], env["USERPROFILE"]) == ("/home/lens", "C:\\Users\\lens")
    assert "AWS_SECRET" not in env


def test_child_finds_its_home_folder(
    sandbox: SandboxedExtractor, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Windows reads the home folder from USERPROFILE; without it Path.home() raises."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert _text(sandbox, b"home") == str(tmp_path)


def test_child_cannot_find_libreoffice(
    sandbox: SandboxedExtractor, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Docling's DOCX backend runs `soffice` when it finds one: outside the memory cap."""
    for name in ("soffice", "libreoffice"):
        tool = tmp_path / (name + (".bat" if sys.platform == "win32" else ""))
        tool.write_text("")
        tool.chmod(0o755)
        assert shutil.which(name, path=str(tmp_path)) is not None
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert _text(sandbox, b"which") == "None None"


def test_child_quiets_docling_logging(sandbox: SandboxedExtractor) -> None:
    assert _text(sandbox, b"logging") == "30 False"  # WARNING, and logging is off besides


@pytest.mark.skipif(sys.platform != "linux", reason="PR_SET_PDEATHSIG is Linux only")
def test_child_is_killed_when_its_parent_dies(sandbox: SandboxedExtractor) -> None:
    assert _text(sandbox, b"pdeathsig") == "9"  # SIGKILL


@pytest.mark.parametrize(
    "bad",
    [
        {"pool_size": 0},
        {"recycle_after": 0},
        {"base_seconds": 0.0},
        {"cap_seconds": -1.0},
        {"unpaged_seconds": math.inf},
        {"poll_seconds": math.nan},
        {"init_seconds": 0.0},
        {"per_page_seconds": -1.0},
        {"memory_bytes": 0},
        {"payload_bytes": 0},
        {"payload_bytes": 2**32},
        {"reply_bytes": 2**32},
    ],
)
def test_invalid_limits_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="sandbox limits"):
        SandboxLimits(**bad)


def test_oversized_payload_refused_before_send(popens: list[subprocess.Popen[bytes]]) -> None:
    box = make_sandbox(payload_bytes=8)
    assert _failure(box, b"echo:123456789") == (FailureReason.TOO_LARGE, "byte_cap_exceeded")
    assert popens == []


def test_unstartable_child_is_extractor_unavailable(popens: list[subprocess.Popen[bytes]]) -> None:
    box = make_sandbox("nope.missing:x")
    with pytest.raises(ExtractorUnavailable):
        box.parse(b"echo:x", META)
    assert popens[0].returncode == 0  # it said init_failed and left: not a start-up timeout


def test_start_up_hang_is_unavailable_after_init_seconds(
    popens: list[subprocess.Popen[bytes]],
) -> None:
    box = make_sandbox(
        "tests.unit.sandbox.probes:hanging_extractor", init_seconds=0.5, cap_seconds=60
    )
    started = time.monotonic()
    with pytest.raises(ExtractorUnavailable):
        box.parse(b"echo:x", META)
    assert time.monotonic() - started < 30  # init_seconds bounds start-up, not cap_seconds
    assert popens[0].returncode != 0  # killed at the init deadline


def test_failed_spawn_is_extractor_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> subprocess.Popen[bytes]:
        raise FileNotFoundError

    monkeypatch.setattr(parser_sandbox.subprocess, "Popen", refuse)
    with pytest.raises(ExtractorUnavailable) as info:
        make_sandbox().parse(b"echo:x", META)
    assert isinstance(info.value.__cause__, FileNotFoundError)


def test_close_stops_the_child(
    sandbox: SandboxedExtractor, popens: list[subprocess.Popen[bytes]]
) -> None:
    assert _text(sandbox, b"echo:x") == "x"
    sandbox.close()
    assert popens[0].returncode == 0  # stdin EOF: the child left on its own


@pytest.mark.parametrize(
    "frame",
    [
        b"{",
        b"\xff\xfe",
        b"[" * 200_000,
        b"[]",
        b'{"type":"ready"}',
        b'{"type":"document","document":{}}',
        b'{"type":"failure","failure":{"reason":"dependency_unavailable","detail_code":""}}',
        b'{"type":"document","document":{},"extra":1}',
    ],
)
def test_malformed_reply_is_bad_reply(frame: bytes) -> None:
    with pytest.raises(IngestionError) as info:
        decode_reply(frame, META)
    assert (info.value.reason, info.value.detail_code) == (FAILED, "parser_bad_reply")


@pytest.mark.parametrize("stream", [b"\x00\x00", b"\x00\x00\x00\x09abc", b"\x00\x01\x00\x00x"])
def test_truncated_or_oversized_frame_is_refused(stream: bytes) -> None:
    with pytest.raises(ValueError, match="frame"):
        read_frame(io.BytesIO(stream), limit=16)


def test_bad_reply_carries_no_reply_bytes() -> None:
    with pytest.raises(IngestionError) as info:
        decode_reply(b'{"text":"secret clause', META)
    assert info.value.__cause__ is None
    assert info.value.__context__ is None  # JSONDecodeError.doc would hold the whole reply (I-1)
    assert "secret" not in f"{info.value!s}{info.value!r}"
