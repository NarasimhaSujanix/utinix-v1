"""Shared fixtures for the parser sandbox tests: every child started, and sandboxes closed."""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterator
from typing import Any, cast

import pytest

from tests.unit.sandbox.support import make_sandbox
from utinix_server import parser_sandbox
from utinix_server.parser_sandbox import SandboxedExtractor


@pytest.fixture
def popens(monkeypatch: pytest.MonkeyPatch) -> list[subprocess.Popen[bytes]]:
    started: list[subprocess.Popen[bytes]] = []
    real = subprocess.Popen

    def record(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        started.append(cast("subprocess.Popen[bytes]", real(*args, **kwargs)))
        return started[-1]

    monkeypatch.setattr(parser_sandbox.subprocess, "Popen", record)
    return started


@pytest.fixture
def boxes(
    popens: list[subprocess.Popen[bytes]],
) -> Iterator[Callable[..., SandboxedExtractor]]:
    made: list[SandboxedExtractor] = []

    def make(**limits: Any) -> SandboxedExtractor:
        made.append(make_sandbox(**limits))
        return made[-1]

    yield make
    for box in made:
        box.close()
