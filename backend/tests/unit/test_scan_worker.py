"""The scan worker loop: scans what is pending, survives a scanner outage, stops on request."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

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
    with pytest.raises(SystemExit, match="UTINIX_DEV_ORG_ID"):
        await scan_worker.run({})
    with pytest.raises(SystemExit) as caught:
        await scan_worker.run({"UTINIX_DEV_ORG_ID": str(uuid.uuid4())})
    assert caught.value.code == 2  # no database URL at all: a configuration error


class _Reached(Exception):
    """`create_engine` was called: the URL got that far."""


async def test_the_scan_worker_reads_its_url_from_the_owner_only_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = tmp_path / "db.url"
    secret.write_text("postgresql://u:pw@127.0.0.1:1/x\n", encoding="utf-8")
    if os.name == "posix":
        secret.chmod(0o600)
    seen: list[str] = []

    def fake_engine(url: str) -> object:
        seen.append(url)
        raise _Reached

    monkeypatch.setattr(scan_worker.vault, "create_engine", fake_engine)
    env = {
        "UTINIX_DEV_ORG_ID": str(uuid.uuid4()),
        "UTINIX_WORKER_DATABASE_URL_FILE": str(secret),
        "UTINIX_WORKER_DATABASE_URL": "postgresql://u:other@127.0.0.1:1/y",
    }
    with pytest.raises(_Reached):
        await scan_worker.run(env)
    assert seen == ["postgresql://u:pw@127.0.0.1:1/x"]  # the file wins
    assert "UTINIX_WORKER_DATABASE_URL" not in env  # popped from the environment


@pytest.mark.parametrize("file_value", ["", "   ", "/nonexistent/db.url"])
async def test_a_bad_or_empty_url_file_exits_2_and_never_falls_back(
    file_value: str, monkeypatch: pytest.MonkeyPatch
) -> None:

    def never(url: str) -> object:
        pytest.fail("connected")

    monkeypatch.setattr(scan_worker.vault, "create_engine", never)
    env = {
        "UTINIX_DEV_ORG_ID": str(uuid.uuid4()),
        "UTINIX_WORKER_DATABASE_URL_FILE": file_value,
        "UTINIX_WORKER_DATABASE_URL": "postgresql://u:pw@127.0.0.1:1/x",
    }
    with pytest.raises(SystemExit) as caught:
        await scan_worker.run(env)
    assert caught.value.code == 2
