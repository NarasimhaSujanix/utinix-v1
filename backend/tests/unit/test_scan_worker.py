"""The scan worker loop: scans what is pending, survives a scanner outage, stops on request."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import pytest

from utinix.contracts.text import MaskedText
from utinix.vault.fakes import EICAR, FakeFileSpace, FakeObjectStore, FakeVirusScanner
from utinix.vault.ports import Caller, ObjectOwner
from utinix_server import scan_worker

OWNER = ObjectOwner("message", uuid.uuid4())


async def _until(check: Callable[[], Awaitable[bool]]) -> None:
    for _ in range(500):  # up to ~5 s
        if await check():
            return
        await asyncio.sleep(0.01)
    pytest.fail("condition not reached")


async def test_the_worker_judges_pending_uploads_then_stops_when_asked() -> None:
    store, scanner, stop = FakeObjectStore(), FakeVirusScanner(), asyncio.Event()
    ok = await store.put(b"notes", mime="text/plain", privacy_class="PER", owner=OWNER)
    bad = await store.put(EICAR, mime="text/plain", privacy_class="PER", owner=OWNER)
    task = asyncio.create_task(scan_worker.work(store, scanner, stop))

    async def done() -> bool:
        return await store.pending() == []

    await _until(done)
    stop.set()
    await asyncio.wait_for(task, 1.0)  # the idle pause wakes on stop
    assert (store.status[ok], store.status[bad]) == ("clean", "blocked")


async def test_a_scanner_outage_leaves_uploads_pending_and_the_worker_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scan_worker, "OUTAGE_BACKOFF_SECONDS", 0.01)
    store, scanner, stop = FakeObjectStore(), FakeVirusScanner(up=False), asyncio.Event()
    waiting = await store.put(b"notes", mime="text/plain", privacy_class="PER", owner=OWNER)
    task = asyncio.create_task(scan_worker.work(store, scanner, stop))
    await asyncio.sleep(0.05)
    assert store.status[waiting] == "pending"
    assert not task.done()
    scanner.up = True

    async def judged() -> bool:
        return store.status[waiting] == "clean"

    await _until(judged)
    stop.set()
    await asyncio.wait_for(task, 1.0)


async def test_the_worker_refuses_to_start_without_its_settings() -> None:
    with pytest.raises(SystemExit, match="UTINIX_WORKER_DATABASE_URL"):
        await scan_worker.run({})


async def test_the_worker_empties_old_trash_in_batches_and_survives_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scan_worker, "PURGE_SECONDS", 0.01)
    monkeypatch.setattr(scan_worker, "PURGE_BATCH", 2)
    stop, now = asyncio.Event(), datetime.now(UTC)
    files = FakeFileSpace(clock=lambda: now - timedelta(days=31))
    alice = Caller(uuid.uuid4(), uuid.uuid4())
    for i in range(5):
        old = await files.create_folder(alice, None, MaskedText(f"old {i}"))
        await files.trash(alice, old)
    files.clock = lambda: now
    recent = await files.create_folder(alice, None, MaskedText("recent"))
    await files.trash(alice, recent)
    real, calls = files.purge_trash, 0

    async def flaky(at: datetime, limit: int = 100) -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError
        return await real(at, limit)

    monkeypatch.setattr(files, "purge_trash", flaky)
    task = asyncio.create_task(scan_worker.purge(files, stop))

    async def emptied() -> bool:
        return set(files.entries) == {recent}

    await _until(emptied)
    stop.set()
    await asyncio.wait_for(task, 1.0)
