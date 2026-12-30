"""`FakeSessionStore` keeps the group and sync rules of Postgres (migrations 0031 and 0032, #83).

The same cases run on Postgres in `tests/integration/test_postgres_sessions.py`.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta

import pytest

from utinix.vault.fakes import FakeSessionStore
from utinix.vault.ports import SignIn

ORG, OTHER = uuid.uuid4(), uuid.uuid4()


def h(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


@pytest.fixture
def store() -> FakeSessionStore:
    return FakeSessionStore(
        known_groups=frozenset({"hr", "all-staff"}),
        paths={"/north/billing": "north-billing", "/south/billing": "south-billing"},
    )


async def open_session(
    store: FakeSessionStore, subject: str, token: str, *groups: str, org: uuid.UUID = ORG
) -> None:
    await store.sign_in(
        SignIn(
            org_id=org,
            subject=subject,
            display_name="Test User",
            email=None,
            groups=frozenset(groups),
            session_hash=h(token),
            csrf_hash=h(f"csrf-{token}"),
            expires_at=store.now + timedelta(hours=8),
            idle_timeout=timedelta(minutes=30),
        )
    )


async def groups_of(store: FakeSessionStore, token: str) -> frozenset[str]:
    found = await store.resolve(h(token))
    assert found is not None
    return found.groups


async def test_same_last_segment_is_not_the_same_group(store: FakeSessionStore) -> None:
    await open_session(store, "KP1", "n", "/north/billing")
    await open_session(store, "KP2", "s", "/south/billing")
    await open_session(store, "KP3", "x", "billing", "/billing", "/north-billing", "/hr")
    assert await groups_of(store, "n") == {"north-billing"}
    assert await groups_of(store, "s") == {"south-billing"}
    assert await groups_of(store, "x") == {"hr"}  # a top-level group is known by its path


async def test_a_bare_name_still_matches_at_sign_in_but_not_in_a_sync(
    store: FakeSessionStore,
) -> None:
    await open_session(store, "KP1", "a", "hr")
    assert await groups_of(store, "a") == {"hr"}
    await store.sync_groups(ORG, "KP1", frozenset({"hr", "/all-staff", "/nowhere"}))
    assert await groups_of(store, "a") == {"all-staff"}
    await store.sync_groups(OTHER, "KP1", frozenset())
    assert await groups_of(store, "a") == {"all-staff"}  # another organisation's sync


async def test_live_subjects_and_ending_sessions(store: FakeSessionStore) -> None:
    await open_session(store, "KP1", "a", "hr")
    store.now += timedelta(minutes=20)
    await open_session(store, "KP2", "b")
    await open_session(store, "KP2", "c")
    await open_session(store, "KP3", "d", org=OTHER)
    assert await store.live_subjects(ORG) == {"KP1", "KP2"}
    store.now += timedelta(minutes=15)  # KP1 has been idle for 35 minutes
    assert await store.live_subjects(ORG) == {"KP2"}
    assert await store.end_user_sessions(ORG, "KP2") == 2
    assert await store.end_user_sessions(ORG, "KP2") == 0
    assert await store.end_user_sessions(ORG, "KP3") == 0
    assert await store.live_subjects(OTHER) == {"KP3"}
