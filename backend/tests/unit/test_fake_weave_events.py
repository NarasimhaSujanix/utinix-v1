"""The in-memory replay buffer and workflow log keep migration 0019's rules, as Postgres does."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from tests.weave_events_contract import SCENARIOS, World
from utinix.vault.fakes import FakeConversations, FakeMessageEventBuffer, FakeWorkflowStepLog
from utinix.vault.ports import Requester


async def fake_world() -> World:
    clock = [datetime.now(UTC)]
    conversations = FakeConversations()
    org = uuid.uuid4()
    alice, bob = Requester(org, uuid.uuid4()), Requester(org, uuid.uuid4())
    carol = Requester(uuid.uuid4(), uuid.uuid4())
    chat = await conversations.create(alice)

    def now() -> datetime:
        clock[0] += timedelta(microseconds=1)  # distinct, increasing times
        return clock[0]

    async def age(minutes: int) -> None:
        clock[0] += timedelta(minutes=minutes)

    async def delete_chat(who: Requester, chat_id: UUID) -> None:
        assert await conversations.delete(who, chat_id)

    return World(
        events=FakeMessageEventBuffer(conversations, now=now),
        steps=FakeWorkflowStepLog(now=now),
        alice=alice,
        bob=bob,
        carol=carol,
        chat=chat,
        age=age,
        delete_chat=delete_chat,
    )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_fakes_keep_the_contract(scenario: Callable[[World], Awaitable[None]]) -> None:
    await scenario(await fake_world())
