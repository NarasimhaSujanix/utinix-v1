"""The Lens worker loop with the Lens file flow on (Lens review of #575).

The chat-file step must never stop knowledge jobs, and a file waiting on a service that is down
must not make the loop spin."""

from __future__ import annotations

import asyncio
from typing import Any, cast

import pytest

from utinix.lens.api import IngestionDeps
from utinix.vault.ports import IngestionQueue
from utinix_server import lens_worker
from utinix_server.chat_file_reader import ChatFileReader


class Queue:
    async def reap(self, stale_after: object) -> int:
        del stale_after
        return 0


def _run(
    monkeypatch: pytest.MonkeyPatch, chat_step: Any, jobs_before_stop: int = 3
) -> tuple[list[str], list[float]]:
    """Runs `work` with fake steps; returns the calls made and the pauses taken."""
    calls: list[str] = []
    pauses: list[float] = []
    stop = asyncio.Event()

    async def job(deps: object) -> None:
        del deps
        calls.append("job")
        if calls.count("job") >= jobs_before_stop:
            stop.set()

    async def chat(reader: object) -> str | None:
        del reader
        calls.append("chat")
        return await chat_step()

    async def pause(stop_: asyncio.Event, seconds: float) -> None:
        del stop_
        pauses.append(seconds)

    async def no_reap(reader: object) -> int:
        del reader
        return 0

    monkeypatch.setattr(lens_worker, "run_pending_job", job)
    monkeypatch.setattr(lens_worker, "read_next_chat_file", chat)
    monkeypatch.setattr(lens_worker, "reap_chat_files", no_reap)
    monkeypatch.setattr(lens_worker, "_pause", pause)
    asyncio.run(
        lens_worker.work(
            cast(IngestionDeps, object()),
            cast(IngestionQueue, Queue()),
            stop,
            chat_files=cast(ChatFileReader, object()),
        )
    )
    return calls, pauses


def test_a_failing_chat_step_does_not_stop_knowledge_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken() -> str | None:
        raise RuntimeError("claim_next failed")

    calls, _ = _run(monkeypatch, broken)
    assert calls.count("job") == 3, "every turn still runs the knowledge job"


def test_a_released_file_makes_the_loop_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def released() -> str | None:
        return "released"

    _, pauses = _run(monkeypatch, released)
    assert pauses == [lens_worker.IDLE_SECONDS] * 3, "one idle pause per turn, no spinning"


def test_a_ready_file_does_not_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ready() -> str | None:
        return "ready"

    _, pauses = _run(monkeypatch, ready)
    assert pauses == []
