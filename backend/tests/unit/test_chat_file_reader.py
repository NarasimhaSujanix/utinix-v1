"""The Lens file flow's worker step on fakes: a chat file becomes masked chunks for its chat.

Each outcome is pinned: ready (chunks stored, counted, timed), failed (Lens refused it),
quarantined (the scan blocked it), released (a service was down, or the scan is not done)."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest

from utinix.contracts.text import MaskedText
from utinix.lens.api import AttachmentDeps, AttachmentUnavailable, default_registry
from utinix.lens.fakes import FakeMask
from utinix.lens.ports import Embedding
from utinix.pulse import METRICS
from utinix.vault.fakes import FakeAttachmentRepository, FakeChatFileStore, FakeObjectStore
from utinix.vault.ports import ATTACHMENT_MIME, NewAttachment, Requester
from utinix_server import chat_file_reader
from utinix_server.chat_file_reader import MAX_RELEASES, ChatFileReader, read_next_chat_file

ME = Requester(uuid4(), uuid4())
TEXT = b"Casual leave is twelve days a year. Call 9876543210 for leave questions.\n"


class Embedder:
    """1024 dimensions, as bge-m3 gives and Vault's column needs."""

    def __init__(self, down: bool = False) -> None:
        self.down = down

    async def embed(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        if self.down:
            raise AttachmentUnavailable("embed")
        return tuple(Embedding(dense=(1.0,) + (0.0,) * 1023, sparse={}) for _ in texts)


async def _world(
    data: bytes = TEXT, verdict: str = "clean", *, embedder_down: bool = False
) -> tuple[ChatFileReader, FakeChatFileStore, UUID, UUID]:
    objects = FakeObjectStore()
    obj = await objects.put(data, mime="text/plain", privacy_class="PER", created_by=ME.user_id)
    objects.status[obj] = verdict
    attachments = FakeAttachmentRepository()
    chat = uuid4()
    row = await attachments.create(
        ME,
        NewAttachment(
            chat_id=chat,
            filename=MaskedText("leave.txt"),
            kind="txt",
            mime=ATTACHMENT_MIME["txt"],
            size_bytes=len(data),
            sha256="a" * 64,
            object_id=obj,
        ),
    )
    files = FakeChatFileStore(attachments)
    lens = AttachmentDeps(
        mask=FakeMask(), embedder=Embedder(embedder_down), registry=default_registry()
    )
    reader = ChatFileReader(files, attachments, objects, lens, worker="lens-1")
    return reader, files, chat, row.id


def _count(outcome: str) -> float:
    return METRICS.registry.get_sample_value("utinix_chat_files_total", {"outcome": outcome}) or 0


async def test_a_clean_file_becomes_masked_chunks_its_owner_can_search() -> None:
    reader, files, chat, file_id = await _world()
    before = _count("ready")
    assert await read_next_chat_file(reader) == "ready"
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert row.status == "ready"
    assert row.chunk_count
    stored = " ".join(c.content for c in files.chunks[file_id])
    assert "twelve days" in stored
    assert "9876543210" not in stored, "masked before it is stored (I-6)"
    hits = await files.search(ME, chat, "casual leave", (1.0,) + (0.0,) * 1023)
    assert hits
    assert hits[0].filename.value == "leave.txt"
    assert await files.search(Requester(ME.org_id, uuid4()), chat, "casual leave", ()) == []
    assert _count("ready") == before + 1
    assert await read_next_chat_file(reader) is None, "nothing left to read"


async def test_a_blocked_file_is_quarantined_and_never_read() -> None:
    reader, files, chat, file_id = await _world(verdict="blocked")
    assert await read_next_chat_file(reader) == "quarantined"
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert row.status == "quarantined"
    assert row.error_code == "blocked_by_scan"
    assert file_id not in files.chunks


async def test_a_file_waiting_for_its_scan_is_not_claimed() -> None:
    reader, files, chat, file_id = await _world(verdict="pending")
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    files.verdicts[row.object_id] = "pending"
    assert await read_next_chat_file(reader) is None


async def test_an_outage_gives_the_file_back_for_the_next_try() -> None:
    reader, _, chat, file_id = await _world(embedder_down=True)
    assert await read_next_chat_file(reader) == "released"
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert row.status == "pending"


async def test_a_file_lens_refuses_fails_with_a_reason_code() -> None:
    reader, _, chat, file_id = await _world(data=b"\x00\x01\x02 not text")
    assert await read_next_chat_file(reader) == "failed"
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert row.status == "failed"
    assert row.error_code
    assert row.error_code.isidentifier(), "a code, never prose (I-1)"


async def test_a_file_stuck_behind_an_outage_fails_after_a_few_tries() -> None:
    """Lens review of #575: a file was claimed and released 9,013 times in 3 s with the embedder
    down. Now it is retried MAX_RELEASES times, then fails with a code the user can act on."""
    reader, _, chat, file_id = await _world(embedder_down=True)
    outcomes = [await read_next_chat_file(reader) for _ in range(MAX_RELEASES)]
    assert outcomes == ["released"] * (MAX_RELEASES - 1) + ["failed"]
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert (row.status, row.error_code) == ("failed", "dependency_unavailable")
    assert await read_next_chat_file(reader) is None, "nothing left to retry"


async def test_a_recovered_service_resets_the_count() -> None:
    reader, _, chat, file_id = await _world(embedder_down=True)
    for _ in range(MAX_RELEASES - 1):
        assert await read_next_chat_file(reader) == "released"
    embedder = reader.lens.embedder
    assert isinstance(embedder, Embedder)
    embedder.down = False
    assert await read_next_chat_file(reader) == "ready"
    assert file_id not in reader.releases
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert row.status == "ready"


async def test_a_file_over_the_chunk_limit_fails_as_too_large(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lens review of #575: a 4.8 MB text file gave over 2,000 chunks and was retried for ever.
    The limit is lowered here so a small file stands in for a long one."""
    monkeypatch.setattr(chat_file_reader, "MAX_CHAT_FILE_CHUNKS", 0)
    reader, files, chat, file_id = await _world()
    assert await read_next_chat_file(reader) == "failed"
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert (row.status, row.error_code) == ("failed", "too_large")
    assert file_id not in files.chunks


async def test_bytes_that_do_not_match_their_hash_fail_and_are_never_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Vault's object store raises ValueError when the stored bytes do not match their sha256.
    The file ends as failed instead of being reaped and retried for ever."""
    reader, files, chat, file_id = await _world()

    async def corrupt(object_id: UUID) -> bytes:
        del object_id
        raise ValueError("stored bytes do not match their recorded sha256")

    monkeypatch.setattr(reader.objects, "get", corrupt)
    assert await read_next_chat_file(reader) == "failed"
    row = await reader.attachments.get(ME, chat, file_id)
    assert row is not None
    assert (row.status, row.error_code) == ("failed", "file_corrupt")
    assert file_id not in files.chunks
