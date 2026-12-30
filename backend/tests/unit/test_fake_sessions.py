"""`FakeSessionStore` keeps the group rules of Postgres (migration 0031, #83)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta

import pytest

from utinix.vault.fakes import FakeSessionStore
from utinix.vault.ports import SignIn

ORG = uuid.uuid4()


def h(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


@pytest.fixture
def store() -> FakeSessionStore:
    return FakeSessionStore(
        known_groups=frozenset({"hr", "all-staff"}),
        paths={"/north/billing": "north-billing", "/south/billing": "south-billing"},
    )


async def open_session(store: FakeSessionStore, subject: str, token: str, *groups: str) -> None:
    await store.sign_in(
        SignIn(
            org_id=ORG,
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
