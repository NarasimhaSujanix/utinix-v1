"""The Postgres `ToolPolicyStore` (#268) keeps the same contract as the fake. The table's own
rules (RLS, checks, grants) are probed with raw SQL in `test_tool_policy_schema.py`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.connection_world import seed_org
from tests.tool_policy_contract import SCENARIOS, World
from utinix.vault.api import create_tool_policy_store
from utinix.vault.ports import Caller

pytestmark = pytest.mark.integration


def add_connector(engine: Engine, org: UUID) -> UUID:
    with engine.begin() as c:
        return c.execute(
            text("INSERT INTO integration.connector (org_id, slug, display_name, kind) "
                 "VALUES (:o, 'sharepoint', 'SharePoint', 'oauth_api') RETURNING id"),
            {"o": org},
        ).scalar_one()  # fmt: skip


@pytest.fixture
def world(migrated_engine: Engine, api_engine: AsyncEngine, worker_engine: AsyncEngine) -> World:
    org_a, (alice, bob, admin, security) = seed_org(migrated_engine, 4)
    org_b, (carol,) = seed_org(migrated_engine, 1)

    async def switch_off(connector: UUID) -> None:
        with migrated_engine.begin() as c:
            c.execute(
                text("UPDATE integration.connector SET enabled = false WHERE id = :c"),
                {"c": connector},
            )

    return World(
        store=create_tool_policy_store(api_engine),
        worker=create_tool_policy_store(worker_engine),
        alice=Caller(org_a, alice),
        bob=Caller(org_a, bob),
        admin=Caller(org_a, admin, frozenset({"platform_admin"})),
        security=Caller(org_a, security, frozenset({"security_admin"})),
        carol=Caller(org_b, carol, frozenset({"platform_admin"})),
        connector_a=add_connector(migrated_engine, org_a),
        connector_b=add_connector(migrated_engine, org_b),
        switch_off=switch_off,
    )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_postgres_keeps_the_contract(
    world: World, scenario: Callable[[World], Awaitable[None]]
) -> None:
    await scenario(world)
