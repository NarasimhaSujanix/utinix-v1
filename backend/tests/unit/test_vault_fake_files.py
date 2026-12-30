"""`FakeFileSpace` keeps migration 0018's rules, so API tests built on it mean what they say."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeFileSpace
from utinix.vault.ports import (
    Caller,
    FileExistsInFolderError,
    FileNotReadyError,
    QuotaExceededError,
)

ORG = uuid.uuid4()


def person(*groups: str, roles: tuple[str, ...] = ()) -> Caller:
    return Caller(ORG, uuid.uuid4(), frozenset(roles), frozenset(groups))


def n(value: str) -> MaskedText:
    return MaskedText(value)


async def test_spaces_are_private_until_shared() -> None:
    files = FakeFileSpace()
    alice, bob = person(), person("ops")
    team = await files.create_folder(alice, None, n("Team"))
    doc = await files.add_file(alice, team, n("a.txt"), b"a", "text/plain")
    assert await files.get(bob, doc) is None
    await files.share(alice, team, "view", group="ops")
    seen = await files.get(bob, doc)
    assert seen is not None
    assert seen.access == "view"
    with pytest.raises(PermissionError):
        await files.add_file(bob, team, n("b.txt"), b"b", "text/plain")


async def test_scan_gates_downloads() -> None:
    files = FakeFileSpace()
    alice = person()
    doc = await files.add_file(alice, None, n("a.txt"), b"a", "text/plain")
    with pytest.raises(FileNotReadyError):
        await files.read(alice, doc)
    object_id = files.entries[doc].object_id
    assert object_id is not None
    await files.objects.record_verdict(object_id, "blocked", move_to="ut-user-files",
                                       engine="test:1", reason="malware")  # fmt: skip
    with pytest.raises(PermissionError):
        await files.read(alice, doc)


async def test_names_trash_moves_and_quota() -> None:
    files = FakeFileSpace()
    alice, admin = person(), person(roles=("platform_admin",))
    a = await files.create_folder(alice, None, n("A"))
    b = await files.create_folder(alice, a, n("B"))
    with pytest.raises(FileExistsInFolderError):
        await files.create_folder(alice, None, n("a"))
    with pytest.raises(ValueError, match="itself"):
        await files.move(alice, a, b)
    await files.trash(alice, a)
    assert [e.name.value for e in await files.trashed(alice)] == ["A"]
    assert await files.restore(alice, a)
    await files.set_quota(admin, alice.user_id or uuid.uuid4(), 4)
    with pytest.raises(QuotaExceededError):
        await files.add_file(alice, None, n("big.bin"), b"12345", "application/x-demo")
    assert await files.usage_by_user(alice) == []


async def test_purge_releases_unused_bytes() -> None:
    files = FakeFileSpace()
    alice = person()
    doc = await files.add_file(alice, None, n("a.txt"), b"a", "text/plain")
    object_id = files.entries[doc].object_id
    await files.trash(alice, doc)
    later = datetime.now(UTC) + timedelta(days=31)
    assert await files.purge_trash(later) == 1
    assert object_id not in files.objects.objects


async def test_restore_and_moves_look_at_every_folder_above() -> None:
    files, alice = FakeFileSpace(), person()
    a = await files.create_folder(alice, None, n("A"))
    b = await files.create_folder(alice, a, n("B"))
    c = await files.add_file(alice, b, n("c.txt"), b"c", "text/plain")
    await files.trash(alice, c)
    await files.trash(alice, a)
    assert await files.restore(alice, c)
    assert [e.id for e in await files.children(alice, None)] == [c]
    with pytest.raises(LookupError):
        await files.move(alice, c, b)
    with pytest.raises(LookupError):
        await files.add_file(alice, b, n("d.txt"), b"d", "text/plain")
    with pytest.raises(ValueError, match="control"):
        await files.rename(alice, c, n("a\x01b"))
