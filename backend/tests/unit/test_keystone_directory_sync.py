"""Directory sync: a removal in the directory reaches the user's next request after a run (#83)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest

from tests.unit.test_keystone import CONFIG, client, setup, sign_in
from utinix.keystone.directory import (
    SyncReport,
    group_paths,
    run_directory_sync,
    sync_directory,
)
from utinix.keystone.fakes import FakeDirectory
from utinix.pulse.attributes import clean
from utinix.vault.fakes import FakeSessionStore

ORG = CONFIG.org_id
HR = "KP00047"  # hr-staff: all-staff and hr at sign-in
PATHS = {"/all-staff": "all-staff", "/hr": "hr", "/north/billing": "commercial"}


def person(*groups: str) -> dict[str, frozenset[str]]:
    return {HR: frozenset(groups)}


async def signed_in(*people: str) -> FakeSessionStore:
    """A store in which each of `people` has one live session."""
    provider, sessions, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
    [(one, user, seen)] = sessions.sessions.values()
    sessions.sessions = {p.encode(): (replace(one, subject=p), user, seen) for p in people}
    sessions.paths = PATHS
    return sessions


async def groups_of(http: httpx.AsyncClient) -> list[str]:
    me = await http.get("/api/v1/me")
    assert me.status_code == 200
    return me.json()["flags"]["groups"]


async def test_a_group_removed_in_the_directory_is_gone_on_the_next_request() -> None:
    provider, sessions, keystone = setup()
    sessions.paths = PATHS
    store = sessions
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        assert await groups_of(http) == ["all-staff", "hr"]
        report = await sync_directory(ORG, FakeDirectory(person("/all-staff")), store)
        assert await groups_of(http) == ["all-staff"]
    assert report == SyncReport(synced=1, signed_out=0, unclear=0, complete=True)


async def test_someone_disabled_or_gone_is_signed_out_and_can_return() -> None:
    provider, sessions, keystone = setup()
    sessions.paths = PATHS
    store = sessions
    async with client(keystone) as first, client(keystone) as second:  # two browsers
        await sign_in(first, provider, "hr-staff")
        await sign_in(second, provider, "hr-staff")
        report = await sync_directory(ORG, FakeDirectory(), store)
        assert (await first.get("/api/v1/me")).status_code == 401
        assert (await second.get("/api/v1/me")).status_code == 401
        # Enabled again: the next sign-in just works, no status is left behind.
        await sign_in(first, provider, "hr-staff")
        assert (await first.get("/api/v1/me")).status_code == 200
    assert report == SyncReport(synced=0, signed_out=1, unclear=0, complete=True)


async def test_only_people_with_a_live_session_in_this_organisation_are_looked_up() -> None:
    store = await signed_in(HR)
    assert await store.live_subjects(uuid.uuid4()) == frozenset()
    assert await store.live_subjects(ORG) == {HR}
    store.now += timedelta(hours=9)
    assert await sync_directory(ORG, FakeDirectory(), store) == SyncReport(0, 0, 0, True)


def test_groups_with_the_same_last_name_stay_apart() -> None:
    claim = ["/north/billing", "/south/billing", "billing", "/", "", "/a//b", "/a\n", 7, None]
    assert group_paths(claim) == {"/north/billing", "/south/billing"}
    assert group_paths(["/" + "x" * 254, "/" + "x" * 255]) == {"/" + "x" * 254}


async def test_the_logs_carry_counts_and_nobody(caplog: pytest.LogCaptureFixture) -> None:
    store = await signed_in(HR)
    with caplog.at_level(logging.DEBUG, logger="utinix.keystone"):
        await sync_directory(ORG, FakeDirectory(), store)
    people, done = caplog.records
    assert done.getMessage() == "keystone.directory_sync.completed"
    # What is left once Pulse has dropped every field it does not know.
    assert clean(vars(people)) == {"utinix.outcome": "signed_out", "utinix.items": 1}
    assert HR not in repr([vars(r) for r in caplog.records])


async def test_the_job_survives_unexpected_errors_and_stops_when_told(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, stop, errors = await signed_in(HR), asyncio.Event(), [ConnectionError(), KeyError(HR)]

    async def live_subjects(_: uuid.UUID) -> frozenset[str]:
        if errors:
            raise errors.pop(0)
        stop.set()
        return frozenset({HR})

    monkeypatch.setattr(store, "live_subjects", live_subjects)
    every = timedelta(milliseconds=1)
    async with asyncio.timeout(5):
        await run_directory_sync(ORG, FakeDirectory(), store, interval=every, stop=stop)
    assert not store.sessions
    failed = [r for r in caplog.records if r.getMessage() == "keystone.directory_sync.failed"]
    assert [clean(vars(r))["error.type"] for r in failed] == ["ConnectionError", "KeyError"]
    assert HR not in caplog.text


@pytest.mark.parametrize(
    ("error", "bad", "report"),
    [
        (LookupError(), "abcdef", SyncReport(3, 2, 6, True)),
        (ConnectionError(), "abcd", SyncReport(5, 2, 0, False)),
        (RuntimeError(), "abcdfghi", SyncReport(1, 2, 0, False)),  # never five in a row
        (ConnectionError(), "abcde", SyncReport(0, 0, 0, False)),
    ],
)
async def test_bad_lookups_hold_back_nobody_else_until_they_look_like_an_outage(
    error: Exception, bad: str, report: SyncReport
) -> None:
    store = await signed_in(*"0abcdefghiz")  # 0 and z are gone
    there = dict.fromkeys("abcdefghi", frozenset({"/all-staff", "/hr"}))
    directory = FakeDirectory(there, dict.fromkeys(bad, error))
    before = dict(store.sessions)
    assert await sync_directory(ORG, directory, store) == report
    assert len(before) - len(store.sessions) == report.signed_out
    assert store.sessions.items() <= before.items()


@pytest.mark.parametrize("call", ["sync_groups", "end_user_sessions"])
async def test_a_failed_write_for_one_person_holds_back_nobody_else(
    call: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = await signed_in("a", "b", "c")
    real = getattr(store, call)

    async def fail_for_a(org_id: uuid.UUID, subject: str, *rest: object) -> object:
        if subject == "a":
            raise KeyError(subject)
        return await real(org_id, subject, *rest)

    monkeypatch.setattr(store, call, fail_for_a)
    there = {"a": frozenset[str]()} if call == "sync_groups" else {}
    report = await sync_directory(ORG, FakeDirectory(there), store)
    assert report == SyncReport(synced=0, signed_out=2, unclear=0, complete=False)
    assert await store.live_subjects(ORG) == {"a"}


@pytest.mark.parametrize(("here", "gone", "held"), [(0, 3, 0), (0, 4, 4), (20, 5, 0), (20, 6, 6)])
async def test_nobody_is_signed_out_when_too_many_look_gone_at_once(
    here: int, gone: int, held: int
) -> None:
    there = {f"h{n}": frozenset[str]() for n in range(here)}
    store = await signed_in(*there, *(f"g{n}" for n in range(gone)))
    report = await sync_directory(ORG, FakeDirectory(there), store)
    assert report == SyncReport(here, gone - held, 0, complete=not held)
    assert len(await store.live_subjects(ORG)) == here + held


async def test_the_interval_must_be_positive() -> None:
    store, stop = await signed_in(), asyncio.Event()
    with pytest.raises(ValueError, match="positive"):
        await run_directory_sync(ORG, FakeDirectory(), store, interval=timedelta(0), stop=stop)
