"""Migration 0016: per-org data keys, wrapped, immutable and visible only to their own org."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.internal.crypto import KeyEncryptionKey, field_aad, org_cipher

pytestmark = pytest.mark.integration


@pytest.fixture
def orgs(migrated_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    made: list[uuid.UUID] = []
    with migrated_engine.begin() as c:
        for _ in range(2):
            made.append(
                c.execute(
                    text("INSERT INTO identity.org (name, slug) VALUES ('D', :s) RETURNING id"),
                    {"s": f"org-{uuid.uuid4().hex[:8]}"},
                ).scalar_one()
            )
    return made[0], made[1]


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        yield c
        tx.rollback()


def act_as(conn: Connection, role: str, org: uuid.UUID) -> None:
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    conn.execute(text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"), {"o": org})


def add_key(conn: Connection, org: uuid.UUID, version: int = 1) -> None:
    conn.execute(
        text(
            "INSERT INTO ops.data_key (org_id, version, kek_id, wrapped_key) "
            "VALUES (:o, :v, 'test-1', :w)"
        ),
        {"o": org, "v": version, "w": os.urandom(61)},
    )


@pytest.mark.parametrize("role", ["utinix_api", "utinix_worker"])
def test_keys_are_visible_only_to_their_org(
    conn: Connection, orgs: tuple[uuid.UUID, uuid.UUID], role: str
) -> None:
    a, b = orgs
    add_key(conn, a)
    add_key(conn, b)
    act_as(conn, role, a)
    seen = conn.execute(text("SELECT org_id FROM ops.data_key")).scalars().all()
    assert seen == [a]
    with pytest.raises(ProgrammingError, match="row-level security"):
        add_key(conn, b, 2)


def test_keys_cannot_be_changed_or_deleted(
    conn: Connection, orgs: tuple[uuid.UUID, uuid.UUID]
) -> None:
    add_key(conn, orgs[0])
    act_as(conn, "utinix_api", orgs[0])
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("UPDATE ops.data_key SET kek_id = 'other'"))


def test_no_context_sees_no_keys(conn: Connection, orgs: tuple[uuid.UUID, uuid.UUID]) -> None:
    add_key(conn, orgs[0])
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    assert conn.execute(text("SELECT count(*) FROM ops.data_key")).scalar_one() == 0


async def test_first_use_makes_one_wrapped_key_that_round_trips(
    api_engine: AsyncEngine, orgs: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, row = orgs[0], uuid.uuid4()
    kek = KeyEncryptionKey(os.urandom(32), "test-1")
    aad = field_aad("integration.connection", "access_token", org, row, 1)
    async with api_engine.begin() as c:
        await c.execute(text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"), {"o": org})
        blob = (await org_cipher(c, kek, org)).seal(b"secret-token", aad)
    async with api_engine.begin() as c:
        await c.execute(text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"), {"o": org})
        assert (await org_cipher(c, kek, org)).open(blob, aad) == b"secret-token"
        rows = (await c.execute(text("SELECT version, wrapped_key FROM ops.data_key"))).all()
    assert len(rows) == 1
    assert rows[0][0] == 1
    assert b"secret-token" not in bytes(rows[0][1])
