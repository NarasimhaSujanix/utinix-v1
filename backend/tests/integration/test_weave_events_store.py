"""The Postgres replay buffer and workflow log (#306) keep the same contract as the fakes. The
tables' own rules (RLS, checks, grants, reapers) are probed with raw SQL in
`test_weave_events_schema.py`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.connection_world import seed_org
from tests.weave_events_contract import SCENARIOS, World
from utinix.vault.api import (
    create_chat_repository,
    create_message_event_buffer,
    create_workflow_step_log,
)
from utinix.vault.ports import Requester

pytestmark = pytest.mark.integration


@pytest.fixture
async def world(migrated_engine: Engine, api_engine: AsyncEngine) -> World:
    org_a, (alice, bob) = seed_org(migrated_engine, 2)
    org_b, (carol,) = seed_org(migrated_engine, 1)
    chats = create_chat_repository(api_engine)
    owner = Requester(org_a, alice)

    async def age(minutes: int) -> None:  # as the owner: time passing, not an API call
        with migrated_engine.begin() as c:
            for table in ("message_event", "workflow_step"):
                c.execute(
                    text(f"UPDATE conversation.{table} SET created_at = "  # noqa: S608 - fixed
                         "created_at - make_interval(mins => :m)"),
                    {"m": minutes},
                )  # fmt: skip

    async def delete_chat(who: Requester, chat_id: UUID) -> None:
        assert await chats.delete(who, chat_id)

    return World(
        events=create_message_event_buffer(api_engine),
        steps=create_workflow_step_log(api_engine),
        alice=owner,
        bob=Requester(org_a, bob),
        carol=Requester(org_b, carol),
        chat=await chats.create(owner),
        age=age,
        delete_chat=delete_chat,
    )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_postgres_keeps_the_contract(
    world: World, scenario: Callable[[World], Awaitable[None]]
) -> None:
    await scenario(world)
