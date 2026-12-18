"""The Postgres `ConnectionStore` (#178): the contract scenarios, plus what only the real table
can show: the token columns hold ciphertext only, and a moved or stale ciphertext never opens."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.connection_contract import SCENARIOS, World, tokens
from tests.integration.connection_world import postgres_world
from utinix.vault.api import create_connection_store
from utinix.vault.internal.crypto import KeyEncryptionKey, field_aad, org_cipher
from utinix.vault.ports import TokenUnavailableError

pytestmark = pytest.mark.integration

KEK = KeyEncryptionKey(os.urandom(32), "test-1")


@pytest.fixture
async def world(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> World:
    return await postgres_world(migrated_engine, api_engine, worker_engine, KEK)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_postgres_keeps_the_contract(
    world: World, scenario: Callable[[World], Awaitable[None]]
) -> None:
    await scenario(world)


def raw(engine: Engine, connection: UUID) -> tuple[bytes, bytes, int]:
    with engine.begin() as c:
        r = c.execute(
            text("SELECT access_token, refresh_token, token_epoch FROM integration.connection "
                 "WHERE id = :i"),
            {"i": connection},
        ).one()  # fmt: skip
    return bytes(r[0]), bytes(r[1]), r[2]


def put_access(engine: Engine, connection: UUID, blob: bytes) -> None:
    with engine.begin() as c:
        c.execute(
            text("UPDATE integration.connection SET access_token = :b WHERE id = :i"),
            {"b": blob, "i": connection},
        )


async def test_token_columns_hold_ciphertext_that_opens_with_the_org_key(
    world: World, migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    info = await world.api.connect(world.alice, world.connector_a, tokens("plain"))
    access, refresh, epoch = raw(migrated_engine, info.id)
    for blob, value in ((access, b"access-plain"), (refresh, b"refresh-plain")):
        assert value not in blob
        assert blob[0] == 1
    org = world.alice.org_id
    async with api_engine.begin() as c:
        await c.execute(text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"), {"o": org})
        cipher = await org_cipher(c, KEK, org)
    aad = field_aad("integration.connection", "access_token", org, info.id, epoch)
    assert cipher.open(access, aad) == b"access-plain"


async def test_a_moved_or_stale_ciphertext_never_opens(
    world: World, migrated_engine: Engine
) -> None:
    alices = await world.api.connect(world.alice, world.connector_a, tokens("alice"))
    bobs = await world.api.connect(world.bob, world.connector_a, tokens("bob"))
    old, _, _ = raw(migrated_engine, alices.id)
    put_access(migrated_engine, bobs.id, old)  # copied into another row
    with pytest.raises(TokenUnavailableError):
        await world.api.tokens(world.bob, bobs.id)
    await world.api.connect(world.alice, world.connector_a, tokens("again"))  # epoch 2
    put_access(migrated_engine, alices.id, old)  # an epoch-1 copy put back
    with pytest.raises(TokenUnavailableError) as caught:
        await world.api.tokens(world.alice, alices.id)
    assert "alice" not in str(caught.value)


async def test_another_kek_fails_closed(world: World, api_engine: AsyncEngine) -> None:
    info = await world.api.connect(world.alice, world.connector_a, tokens("one"))
    stranger = create_connection_store(api_engine, KeyEncryptionKey(os.urandom(32), "test-1"))
    with pytest.raises(TokenUnavailableError):
        await stranger.tokens(world.alice, info.id)
