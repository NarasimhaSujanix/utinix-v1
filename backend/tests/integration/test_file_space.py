"""Personal file space (migration 0018) on real Postgres: row-level security decides who sees,
adds, renames, moves and shares; bytes go through the scanned object store."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault import api as vault
from utinix.vault.api import (
    create_file_space,
    create_object_store_from_env,
    create_scanner_store_from_env,
)
from utinix.vault.fakes import EICAR, FakeVirusScanner
from utinix.vault.ports import (
    Caller,
    FileExistsInFolderError,
    FileNotReadyError,
    FileSpace,
    ManagedObjectStore,
    QuotaExceededError,
    ScannerStore,
    Upload,
)

pytestmark = pytest.mark.integration


def n(value: str) -> MaskedText:
    return MaskedText(value)


class World:
    def __init__(self, api: AsyncEngine, worker: AsyncEngine, root: Path) -> None:
        self.org = uuid.uuid4()
        objects = create_object_store_from_env(api, self.org, {}, root)
        self.scanner: ScannerStore = create_scanner_store_from_env(worker, self.org, {}, root)
        self.files: FileSpace = create_file_space(api, self.org, objects)
        self.purger: FileSpace = create_file_space(
            worker, self.org, create_object_store_from_env(worker, self.org, {}, root)
        )

    def person(self, *groups: str, roles: tuple[str, ...] = ()) -> Caller:
        return Caller(self.org, uuid.uuid4(), frozenset(roles), frozenset(groups))

    async def clean(self, files: FileSpace, who: Caller, entry: uuid.UUID) -> None:
        found = await files.get(who, entry)
        assert found is not None
        object_id = await object_of(self, entry)
        await self.scanner.record_verdict(
            object_id, "clean", move_to="ut-user-files", engine="test:1"
        )


_OBJECTS: dict[uuid.UUID, Engine] = {}


async def object_of(world: World, entry: uuid.UUID) -> uuid.UUID:
    engine = _OBJECTS[world.org]
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT object_id FROM storage.file_entry WHERE id = :i"), {"i": entry}
        ).scalar_one()


@pytest.fixture
def world(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, migrated_engine: Engine, tmp_path: Path
) -> World:
    made = World(api_engine, worker_engine, tmp_path)
    _OBJECTS[made.org] = migrated_engine
    return made


async def test_my_space_is_mine_alone(world: World) -> None:
    alice, bob = world.person(), world.person()
    docs = await world.files.create_folder(alice, None, n("Docs"))
    sop = await world.files.add_file(alice, docs, n("sop.txt"), b"wear gloves", "text/plain")
    assert [e.name.value for e in await world.files.children(alice, None)] == ["Docs"]
    listed = await world.files.children(alice, docs)
    assert [(e.name.value, e.access, e.scan, e.size_bytes) for e in listed] == [
        ("sop.txt", "owner", "pending", 11)
    ]
    assert await world.files.children(bob, None) == []
    assert await world.files.get(bob, sop) is None
    with pytest.raises(LookupError):
        await world.files.children(bob, docs)
    with pytest.raises(LookupError):
        await world.files.read(bob, sop)


async def test_download_waits_for_a_clean_scan(world: World) -> None:
    alice = world.person()
    sop = await world.files.add_file(alice, None, n("sop.txt"), b"wear gloves", "text/plain")
    with pytest.raises(FileNotReadyError):
        await world.files.read(alice, sop)
    await world.clean(world.files, alice, sop)
    entry, data = await world.files.read(alice, sop)
    assert (entry.scan, data) == ("clean", b"wear gloves")


async def test_names_are_unique_per_folder_ignoring_case(world: World) -> None:
    alice = world.person()
    await world.files.create_folder(alice, None, n("Reports"))
    with pytest.raises(FileExistsInFolderError):
        await world.files.create_folder(alice, None, n("reports"))
    with pytest.raises(FileExistsInFolderError):
        await world.files.add_file(alice, None, n("REPORTS"), b"x", "text/plain")
    other = await world.files.create_folder(alice, None, n("Other"))
    with pytest.raises(FileExistsInFolderError):
        await world.files.rename(alice, other, n("reports"))


async def test_a_group_share_reaches_members_and_everything_inside(world: World) -> None:
    alice, bob, carol = world.person(), world.person("ops-west"), world.person("finance")
    team = await world.files.create_folder(alice, None, n("Team"))
    sub = await world.files.create_folder(alice, team, n("Shift plans"))
    plan = await world.files.add_file(alice, sub, n("week1.csv"), b"a,b\n", "text/csv")
    await world.files.share(alice, team, "view", group="ops-west")
    assert [e.name.value for e in await world.files.shared_with_me(bob)] == ["Team"]
    seen = await world.files.get(bob, plan)
    assert seen is not None
    assert seen.access == "view"
    assert [e.name.value for e in await world.files.path(bob, plan)] == [
        "Team", "Shift plans", "week1.csv"
    ]  # fmt: skip
    assert await world.files.shared_with_me(carol) == []
    assert await world.files.get(carol, plan) is None
    with pytest.raises(PermissionError):
        await world.files.add_file(bob, sub, n("mine.txt"), b"x", "text/plain")
    assert not await world.files.rename(bob, plan, n("renamed.csv"))


async def test_edit_grantees_add_and_rename_but_never_move_trash_or_share(world: World) -> None:
    alice, bob = world.person(), world.person()
    shared = await world.files.create_folder(alice, None, n("Shared"))
    await world.files.share(alice, shared, "edit", user_id=bob.user_id)
    added = await world.files.add_file(bob, shared, n("bob.txt"), b"from bob", "text/plain")
    entry = await world.files.get(alice, added)
    assert entry is not None
    assert (entry.owner_id, entry.access) == (alice.user_id, "owner")  # the folder owner's
    assert await world.files.rename(bob, added, n("bob-v2.txt"))
    assert not await world.files.trash(bob, added)
    assert not await world.files.move(bob, added, None)
    with pytest.raises(PermissionError):
        await world.files.share(bob, added, "view", group="anyone")
    assert (await world.files.usage(alice)).bytes == len(b"from bob")


async def test_trash_hides_shares_and_restore_brings_them_back(world: World) -> None:
    alice, bob = world.person(), world.person()
    folder = await world.files.create_folder(alice, None, n("Folder"))
    inner = await world.files.add_file(alice, folder, n("a.txt"), b"a", "text/plain")
    await world.files.share(alice, inner, "view", user_id=bob.user_id)
    assert await world.files.trash(alice, folder)
    assert await world.files.children(alice, None) == []
    assert [e.name.value for e in await world.files.trashed(alice)] == ["Folder"]
    assert await world.files.get(bob, inner) is None  # inside the trash, not shared any more
    assert await world.files.restore(alice, folder)
    assert await world.files.get(bob, inner) is not None


async def test_moves_stay_in_the_owners_space_and_never_loop(world: World) -> None:
    alice, bob = world.person(), world.person()
    a = await world.files.create_folder(alice, None, n("A"))
    b = await world.files.create_folder(alice, a, n("B"))
    with pytest.raises(ValueError, match="itself"):
        await world.files.move(alice, a, b)
    theirs = await world.files.create_folder(bob, None, n("Bob's"))
    with pytest.raises(LookupError):
        await world.files.move(alice, b, theirs)
    assert await world.files.move(alice, b, None)
    assert {e.name.value for e in await world.files.children(alice, None)} == {"A", "B"}


async def test_quota_counts_the_trash_and_admins_see_totals_only(world: World) -> None:
    alice = world.person()
    admin = world.person(roles=("platform_admin",))
    await world.files.set_quota(admin, alice.user_id or uuid.uuid4(), 10)
    first = await world.files.add_file(alice, None, n("a.bin"), b"123456", "application/x-demo")
    await world.files.trash(alice, first)
    with pytest.raises(QuotaExceededError):
        await world.files.add_file(alice, None, n("b.bin"), b"123456", "application/x-demo")
    totals = await world.files.usage_by_user(admin)
    assert [(u.user_id, u.files, u.trashed_bytes, u.bytes_limit) for u in totals] == [
        (alice.user_id, 1, 6, 10)
    ]
    assert await world.files.usage_by_user(alice) == []
    with pytest.raises(PermissionError):
        await world.files.set_quota(alice, alice.user_id or uuid.uuid4(), 10**12)


async def test_purge_frees_old_trash_only(world: World, migrated_engine: Engine) -> None:
    alice = world.person()
    old = await world.files.add_file(alice, None, n("old.txt"), b"old bytes", "text/plain")
    new = await world.files.add_file(alice, None, n("new.txt"), b"new bytes", "text/plain")
    await world.files.trash(alice, old)
    await world.files.trash(alice, new)
    old_object = await object_of(world, old)
    with migrated_engine.begin() as conn:  # age the first trash, as alice
        conn.execute(
            text("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
            {"o": world.org, "u": alice.user_id},
        )
        conn.execute(
            text("UPDATE storage.file_entry SET trashed_at = now() - interval '31 days' "
                 "WHERE id = :i"), {"i": old},
        )  # fmt: skip
    assert await world.purger.purge_trash(datetime.now(UTC) + timedelta(days=2)) == 1
    assert [e.name.value for e in await world.files.trashed(alice)] == ["new.txt"]
    with migrated_engine.connect() as conn:
        released = conn.execute(
            text("SELECT deleted_at IS NOT NULL FROM storage.stored_object WHERE id = :i"),
            {"i": old_object},
        ).scalar_one()
    assert released


async def test_the_scan_job_releases_clean_files_and_keeps_eicar(world: World) -> None:
    alice = world.person()
    ok = await world.files.add_file(alice, None, n("ok.txt"), b"fine", "text/plain")
    bad = await world.files.add_file(alice, None, n("bad.txt"), b"x" + EICAR, "text/plain")
    waiting = await world.scanner.pending()
    assert {p.owner_kind for p in waiting} == {"user_space"}
    assert await vault.scan_uploads(world.scanner, FakeVirusScanner()) == (1, 1)
    assert (await world.files.read(alice, ok))[1] == b"fine"
    with pytest.raises(PermissionError):
        await world.files.read(alice, bad)
    listed = {e.name.value: e.scan for e in await world.files.children(alice, None)}
    assert listed == {"bad.txt": "blocked", "ok.txt": "clean"}


def test_file_space_keeps_the_owner_kinds_of_earlier_migrations(migrated_engine: Engine) -> None:
    """0028 adds `user_space` to the owner-kind check and keeps 0020's `chat_attachment`."""
    with migrated_engine.begin() as conn:
        check = conn.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'stored_object_owner_kind_check'"
            )
        ).scalar_one()
    assert "'user_space'" in check
    assert "'chat_attachment'" in check


async def test_clean_files_in_a_file_space_go_to_the_user_files_bucket(
    world: World, migrated_engine: Engine
) -> None:
    alice = world.person()
    entry = await world.files.add_file(alice, None, n("notes.txt"), b"notes", "text/plain")
    assert await vault.scan_uploads(world.scanner, FakeVirusScanner()) == (1, 0)
    with migrated_engine.begin() as conn:
        bucket = conn.execute(
            text(
                "SELECT o.bucket FROM storage.stored_object o JOIN storage.file_entry e "
                "ON e.object_id = o.id WHERE e.id = :i"
            ),
            {"i": entry},
        ).scalar_one()
    assert bucket == "ut-user-files"


async def test_directory_finds_active_people_and_groups(
    world: World, migrated_engine: Engine
) -> None:
    alice = world.person()
    with migrated_engine.begin() as conn:
        conn.execute(text("INSERT INTO identity.org (id, name, slug) VALUES (:o, 'T', :s)"),
                     {"o": world.org, "s": f"t-{world.org.hex[:8]}"})  # fmt: skip
        conn.execute(
            text("INSERT INTO identity.app_user (org_id, idp_subject, display_name, email, status) "
                 "VALUES (:o, 'a', 'Priya Shah', 'priya@example.test', 'active'), "
                 "(:o, 'b', 'Priyanka Old', 'old@example.test', 'left')"),
            {"o": world.org},
        )  # fmt: skip
        conn.execute(
            text("INSERT INTO identity.user_group (org_id, name, source) "
                 "VALUES (:o, 'priya-team', 'local')"), {"o": world.org},
        )  # fmt: skip
    found = await world.files.directory(alice, "priya")
    assert [(m.kind, m.name) for m in found] == [("person", "Priya Shah"), ("group", "priya-team")]
    assert await world.files.directory(alice, "%") == []


async def test_restore_leaves_a_folder_whose_parent_is_in_the_trash(world: World) -> None:
    """Restored under a trashed grandparent, the file would stay hidden and then be purged."""
    alice = world.person()
    a = await world.files.create_folder(alice, None, n("A"))
    b = await world.files.create_folder(alice, a, n("B"))
    c = await world.files.add_file(alice, b, n("c.txt"), b"c", "text/plain")
    assert await world.files.trash(alice, c)
    assert await world.files.trash(alice, a)
    assert await world.files.restore(alice, c)
    assert [e.id for e in await world.files.children(alice, None)] == [c]
    # Nothing is added to, or moved into, a folder that is itself inside the trash.
    with pytest.raises(LookupError):
        await world.files.add_file(alice, b, n("d.txt"), b"d", "text/plain")
    with pytest.raises(LookupError):
        await world.files.create_folder(alice, b, n("D"))
    with pytest.raises(LookupError):
        await world.files.move(alice, c, b)
    # With its folders live, a file goes back where it was.
    assert await world.files.restore(alice, a)
    assert await world.files.move(alice, c, b)
    assert await world.files.trash(alice, c)
    assert await world.files.restore(alice, c)
    assert [e.id for e in await world.files.children(alice, b)] == [c]


class _PurgedAfterPut:
    """The org's object store, with a trash purge that runs right after the first `put`."""

    def __init__(self, inner: ManagedObjectStore, purge: Callable[[], Awaitable[int]]) -> None:
        self._inner, self._purge, self.puts = inner, purge, 0

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def put(self, data: Upload, **row: Any) -> uuid.UUID:
        object_id = await self._inner.put(data, **row)
        self.puts += 1
        if self.puts == 1:
            await self._purge()
        return object_id


async def test_uploading_a_file_again_survives_a_purge_of_its_old_copy(
    world: World, api_engine: AsyncEngine, migrated_engine: Engine, tmp_path: Path
) -> None:
    """`put` hands back the old, unused copy of the same bytes; the purge must not take it."""
    alice = world.person()
    old = await world.files.add_file(alice, None, n("a.txt"), b"same bytes", "text/plain")
    await world.files.trash(alice, old)
    later = datetime.now(UTC) + timedelta(days=40)
    with migrated_engine.begin() as conn:  # the entry is gone, its bytes not yet released
        conn.execute(text("DELETE FROM storage.file_entry WHERE id = :i"), {"i": old})
    objects = create_object_store_from_env(api_engine, world.org, {}, tmp_path)
    racing = _PurgedAfterPut(objects, lambda: world.purger.purge_trash(later))
    files = create_file_space(api_engine, world.org, cast("ManagedObjectStore", racing))
    new = await files.add_file(alice, None, n("b.txt"), BytesIO(b"same bytes"), "text/plain")
    assert racing.puts == 2
    await world.clean(world.files, alice, new)
    assert (await world.files.read(alice, new))[1] == b"same bytes"
    await world.purger.purge_trash(later)
    assert (await world.files.read(alice, new))[1] == b"same bytes", "bytes in use are kept"


async def test_a_purge_releases_more_files_than_one_batch(
    world: World, migrated_engine: Engine
) -> None:
    alice = world.person()
    folder = await world.files.create_folder(alice, None, n("Old"))
    for i in range(5):
        await world.files.add_file(alice, folder, n(f"{i}.txt"), b"%d" % i, "text/plain")
    await world.files.trash(alice, folder)
    later = datetime.now(UTC) + timedelta(days=31)
    assert await world.purger.purge_trash(later, limit=2) == 1
    with migrated_engine.connect() as conn:
        left = conn.execute(
            text(
                "SELECT count(*) FROM storage.stored_object "
                "WHERE org_id = :o AND deleted_at IS NULL"
            ),
            {"o": world.org},
        ).scalar_one()
    assert left == 0
    assert (await world.files.usage(alice)).trashed_bytes == 0
