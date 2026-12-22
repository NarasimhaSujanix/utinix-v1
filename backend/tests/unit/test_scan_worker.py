"""The scan worker loop: scans what is pending, survives a scanner outage, stops on request."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable

import pytest

from utinix.vault.fakes import EICAR, FakeObjectStore, FakeVirusScanner
from utinix.vault.ports import ObjectOwner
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
