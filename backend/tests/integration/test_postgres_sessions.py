"""Migration 0014 and Vault's `SessionStore` on real Postgres, as the API login.

The API has no grant on `identity.session`: it signs in, resolves and signs out only through
the functions, which keep row-level security on by acting as `utinix_keystone_owner`.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import create_session_store
from utinix.vault.ports import SessionStore, SignIn

pytestmark = pytest.mark.integration


def h(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


@pytest.fixture
def org(migrated_engine: Engine) -> uuid.UUID:
    """An organisation with directory groups hr and all-staff, and a local group."""
    with migrated_engine.begin() as conn:
        org_id = conn.execute(
            text("INSERT INTO identity.org (name, slug) VALUES ('DISCOM', :s) RETURNING id"),
            {"s": f"org-{uuid.uuid4().hex[:8]}"},
        ).scalar_one()
        for name, source in (("hr", "idp"), ("all-staff", "idp"), ("pilot", "local")):
            conn.execute(
                text(
                    "INSERT INTO identity.user_group (org_id, name, source, external_id) "
                    "VALUES (:o, :n, :s, CASE WHEN :s = 'idp' THEN :n END)"
                ),
                {"o": org_id, "n": name, "s": source},
            )
    return org_id


def sign_in(
    org: uuid.UUID,
    subject: str,
    groups: set[str],
    token: str,
    expires_at: datetime | None = None,
) -> SignIn:
    return SignIn(
        org_id=org,
        subject=subject,
        display_name="Test User",
        email=None,
        groups=frozenset(groups),
        session_hash=h(token),
        csrf_hash=h(f"csrf-{token}"),
        expires_at=expires_at or datetime.now(UTC) + timedelta(hours=8),
        idle_timeout=timedelta(minutes=30),
    )


async def test_sign_in_creates_the_user_and_syncs_directory_groups(
    api_engine: AsyncEngine, migrated_engine: Engine, org: uuid.UUID
) -> None:
    store = create_session_store(api_engine)
    claims = {"hr", "all-staff", "unknown", "pilot"}  # pilot is local: not the directory's
    user = await store.sign_in(sign_in(org, "KP00047", claims, "t1"))
    assert user is not None
    found = await store.resolve(h("t1"))
    assert found is not None
    assert found.user_id == user
    assert found.subject == "KP00047"
    assert found.groups == {"hr", "all-staff"}  # unknown groups map to nothing
    assert found.roles == frozenset()
    assert found.csrf_hash == h("csrf-t1")

    # The directory drops hr: the next sign-in removes it, and keeps the same user.
    again = await store.sign_in(sign_in(org, "KP00047", {"all-staff"}, "t2"))
    assert again == user
    later = await store.resolve(h("t2"))
    assert later is not None
    assert later.groups == {"all-staff"}

    with migrated_engine.begin() as conn:  # a local membership is not the directory's to remove
        group = conn.execute(
            text("SELECT id FROM identity.user_group WHERE org_id = :o AND name = 'pilot'"),
            {"o": org},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO identity.group_member (org_id, group_id, user_id, source) "
                "VALUES (:o, :g, :u, 'local')"
            ),
            {"o": org, "g": group, "u": user},
        )
    await store.sign_in(sign_in(org, "KP00047", {"all-staff"}, "t3"))
    kept = await store.resolve(h("t3"))
    assert kept is not None
    assert kept.groups == {"all-staff", "pilot"}


async def test_roles_come_from_live_grants(
    api_engine: AsyncEngine, migrated_engine: Engine, org: uuid.UUID
) -> None:
    store = create_session_store(api_engine)
    admin = await store.sign_in(sign_in(org, "KP00114", {"all-staff"}, "a1"))
    owner = await store.sign_in(sign_in(org, "KP00109", {"all-staff"}, "o1"))
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO identity.role_assignment (org_id, user_id, role, granted_by) "
                "VALUES (:o, :u, 'knowledge_owner', :b)"
            ),
            {"o": org, "u": owner, "b": admin},
        )
        conn.execute(
            text(
                "INSERT INTO identity.role_assignment (org_id, user_id, role, granted_by, "
                "granted_at, expires_at) "
                "VALUES (:o, :u, 'auditor', :b, now() - interval '2 days', "
                "now() - interval '1 day')"
            ),
            {"o": org, "u": owner, "b": admin},
        )
    found = await store.resolve(h("o1"))
    assert found is not None
    assert found.roles == {"knowledge_owner"}  # the expired grant is gone


async def test_expiry_idle_timeout_and_sign_out(
    api_engine: AsyncEngine, migrated_engine: Engine, org: uuid.UUID
) -> None:
    store = create_session_store(api_engine)
    await store.sign_in(sign_in(org, "KP00001", {"all-staff"}, "idle"))
    soon = datetime.now(UTC) + timedelta(seconds=1)
    await store.sign_in(sign_in(org, "KP00002", {"all-staff"}, "old", expires_at=soon))
    await store.sign_in(sign_in(org, "KP00003", {"all-staff"}, "out"))
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE identity.session SET last_seen_at = now() - interval '31 minutes' "
                "WHERE id_hash = :h"
            ),
            {"h": h("idle")},
        )
        conn.execute(
            text(
                "UPDATE identity.session SET expires_at = now() - interval '1 second', "
                "created_at = now() - interval '9 hours' WHERE id_hash = :h"
            ),
            {"h": h("old")},
        )
    assert await store.resolve(h("idle")) is None
    assert await store.resolve(h("old")) is None
    assert await store.resolve(h("out")) is not None
    assert await store.end(h("out"))
    assert await store.resolve(h("out")) is None
    assert not await store.end(h("out"))
    assert await store.resolve(h("never-issued")) is None


async def test_a_suspended_user_gets_no_session_and_loses_the_open_one(
    api_engine: AsyncEngine, migrated_engine: Engine, org: uuid.UUID
) -> None:
    store = create_session_store(api_engine)
    user = await store.sign_in(sign_in(org, "KP00099", {"all-staff"}, "s1"))
    with migrated_engine.begin() as conn:
        conn.execute(
            text("UPDATE identity.app_user SET status = 'suspended' WHERE id = :u"), {"u": user}
        )
    assert await store.resolve(h("s1")) is None
    assert await store.sign_in(sign_in(org, "KP00099", {"all-staff"}, "s2")) is None


async def test_the_api_login_cannot_read_sessions_directly(api_engine: AsyncEngine) -> None:
    async with api_engine.connect() as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("SELECT id_hash FROM identity.session"))


# Migration 0031: groups by full directory path (#83, I-5).


def add_group(engine: Engine, org: uuid.UUID, name: str, path: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO identity.user_group (org_id, name, source, external_id) "
                "VALUES (:o, :n, 'idp', :p)"
            ),
            {"o": org, "n": name, "p": path},
        )


async def groups_of(store: SessionStore, token: str) -> frozenset[str]:
    found = await store.resolve(h(token))
    assert found is not None
    return found.groups


async def test_two_groups_with_the_same_last_segment_stay_two_groups(
    api_engine: AsyncEngine, migrated_engine: Engine, org: uuid.UUID
) -> None:
    add_group(migrated_engine, org, "north-billing", "/north/billing")
    add_group(migrated_engine, org, "south-billing", "/south/billing")
    store = create_session_store(api_engine)
    await store.sign_in(sign_in(org, "KP00201", {"/north/billing"}, "north"))
    await store.sign_in(sign_in(org, "KP00202", {"/south/billing"}, "south"))
    await store.sign_in(sign_in(org, "KP00203", {"billing", "/billing", "/west/billing"}, "west"))
    assert await groups_of(store, "north") == {"north-billing"}
    assert await groups_of(store, "south") == {"south-billing"}
    assert await groups_of(store, "west") == frozenset()

    await store.sign_in(sign_in(org, "KP00201", {"/south/billing"}, "moved"))
    assert await groups_of(store, "moved") == {"south-billing"}
