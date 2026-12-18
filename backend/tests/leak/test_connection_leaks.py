"""Leak probe for connector connections (#178): never across orgs, never another person's.

Probes go through the store (as a person and as a worker) and through raw SQL as each runtime
role, so a missing policy shows up even if the repository filtered correctly by accident.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.connection_contract import (
    World,
    connections_never_cross_orgs,
    personal_connection_is_the_owners,
    tokens,
)
from tests.integration.connection_world import postgres_world
from utinix.vault.internal.crypto import KeyEncryptionKey
from utinix.vault.ports import Caller

pytestmark = [pytest.mark.integration, pytest.mark.leak]

TABLES = ("integration.connection", "integration.connector", "integration.sync_cursor")


@pytest.fixture
async def world(
    migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> World:
    return await postgres_world(
        migrated_engine, api_engine, worker_engine, KeyEncryptionKey(os.urandom(32), "test-1")
    )


async def test_store_never_crosses_orgs(world: World) -> None:
    await connections_never_cross_orgs(world)


async def test_store_never_shows_another_persons_connection(world: World) -> None:
    await personal_connection_is_the_owners(world)


async def org_a_rows(world: World, engine: Engine) -> None:
    a = await world.api.connect(world.alice, world.connector_a, tokens("a"))
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO integration.sync_cursor (org_id, connection_id, resource) "
                 "VALUES (:o, :c, 'drive-1')"),
            {"o": world.alice.org_id, "c": a.id},
        )  # fmt: skip


@pytest.mark.parametrize("role", ["utinix_api", "utinix_worker"])
@pytest.mark.parametrize("context", ["other-org-admin", "no-context"])
async def test_raw_sql_sees_nothing_of_another_org(
    world: World, migrated_engine: Engine, role: str, context: str
) -> None:
    await org_a_rows(world, migrated_engine)
    other: Caller = world.carol
    with migrated_engine.connect() as c, c.begin():
        c.execute(text(f"SET LOCAL ROLE {role}"))
        if context == "other-org-admin":
            c.execute(
                text("SELECT ops.set_request_context(:o, :u, '{}', '{platform_admin}')"),
                {"o": other.org_id, "u": other.user_id},
            )
        for table in TABLES:
            seen = c.execute(
                text(f"SELECT count(*) FROM {table} WHERE org_id = :o"),  # noqa: S608 - constant
                {"o": world.alice.org_id},
            ).scalar_one()
            assert seen == 0, f"{role} in {context} saw {seen} rows of {table}"
