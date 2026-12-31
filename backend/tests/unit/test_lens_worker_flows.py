"""The Lens worker in both file flows (ADR 0035): `normal` reads no chat file, and in `lens` a
chat file read ahead of a knowledge job takes nothing from that job's deadline."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest

from utinix.lens.api import (
    CHAT,
    Embedding,
    IngestionDeps,
    IngestionJob,
    JobState,
    default_registry,
)
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.vault.ports import MAX_ATTACHMENT_BYTES, MAX_CHAT_FILE_CHUNKS, IngestionQueue
from utinix_server import lens_worker
from utinix_server.chat_file_reader import ChatFileReader

from .test_chat_file_reader import ME
from .test_chat_file_reader import _world as chat_world  # pyright: ignore[reportPrivateUsage] - same fakes

RULES = b"# Leave Rules\n\nCasual leave is twelve days a year."


class _Queue:
    async def reap(self, older_than: timedelta) -> int:
        del older_than
        return 0


class _SlowEmbedder:
    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        await asyncio.sleep(0.6)
        return tuple(Embedding(dense=(1.0,) + (0.0,) * 1023, sparse={}) for _ in texts)


async def _knowledge(deadline: float = 900.0) -> IngestionDeps:
    deps = IngestionDeps(
        objects=FakeObjectStore({"object": RULES}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
        job_deadline_seconds=deadline,
    )
    job = IngestionJob("job", "c1", "object", "rules", JobState.PENDING, filename="rules.md")
    await deps.jobs.create(job, idempotency_key="key")
    return deps


async def _work_until_done(
    deps: IngestionDeps, chat_files: ChatFileReader | None, monkeypatch: pytest.MonkeyPatch
) -> IngestionJob:
    """The real loop, stopped after its first knowledge job."""
    stop, done = asyncio.Event(), list[IngestionJob]()
    run_pending_job = lens_worker.run_pending_job

    async def once(deps: IngestionDeps) -> IngestionJob | None:
        job = await run_pending_job(deps)
        if job is not None:
            done.append(job)
            stop.set()
        return job

    monkeypatch.setattr(lens_worker, "run_pending_job", once)
    queue = cast("IngestionQueue", _Queue())
    await asyncio.wait_for(lens_worker.work(deps, queue, stop, chat_files), 20)
    return done[0]


async def test_normal_reads_knowledge_files_and_no_chat_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    touched: list[ChatFileReader | None] = []  # the worker swallows what a chat step raises

    async def never(reader: ChatFileReader | None) -> None:
        touched.append(reader)

    monkeypatch.setattr(lens_worker, "read_next_chat_file", never)
    monkeypatch.setattr(lens_worker, "reap_chat_files", never)
    job = await _work_until_done(await _knowledge(), None, monkeypatch)
    assert job.state is JobState.SUCCEEDED
    assert touched == []


async def test_a_slow_chat_file_takes_nothing_from_the_knowledge_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader, _, chat, file_id = await chat_world()
    slow = replace(reader, lens=replace(reader.lens, embedder=_SlowEmbedder()))
    # The chat file alone takes longer than the whole knowledge job may.
    job = await _work_until_done(await _knowledge(deadline=0.5), slow, monkeypatch)
    assert job.state is JobState.SUCCEEDED
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert row.status == "ready"


@pytest.mark.parametrize(("flow", "reads"), [(None, False), ("normal", False), ("lens", True)])
async def test_the_setting_decides_whether_the_worker_reads_chat_files(
    flow: str | None, reads: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    given: list[ChatFileReader | None] = []

    async def work(*args: object) -> None:
        given.append(cast("ChatFileReader | None", args[3]))

    monkeypatch.setattr(lens_worker, "work", work)
    env = {
        "UTINIX_WORKER_DATABASE_URL": "postgresql+psycopg://w:w@127.0.0.1:1/none",
        "UTINIX_DEV_ORG_ID": str(uuid4()),
        "UTINIX_OBJECT_STORE": "local",
        "UTINIX_OBJECT_ROOT": str(tmp_path),
    }
    await lens_worker.run(env if flow is None else env | {"UTINIX_FILE_FLOW": flow})
    assert [reader is not None for reader in given] == [reads]


def test_every_file_vault_takes_for_a_chat_is_within_what_lens_reads() -> None:
    assert CHAT.intake.max_bytes is not None
    assert CHAT.intake.max_bytes >= MAX_ATTACHMENT_BYTES
    assert CHAT.max_chunks == MAX_CHAT_FILE_CHUNKS
