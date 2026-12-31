"""The in-memory chat store keeps Shield's flag and drops a title as Postgres does (#534)."""

from __future__ import annotations

import uuid

import pytest

from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeConversations
from utinix.vault.ports import AssistantReply, Requester

ALICE = Requester(org_id=uuid.uuid4(), user_id=uuid.uuid4())
AUTOMATIC = MaskedText("an insult")


async def test_the_flag_comes_back_on_the_reply_only() -> None:
    store = FakeConversations()
    chat = await store.create(ALICE)
    await store.add_user_message(ALICE, chat, AUTOMATIC)
    await store.add_reply(
        ALICE, chat, AssistantReply("answered", MaskedText("Hello"), question_flagged=True)
    )
    await store.add_reply(ALICE, chat, AssistantReply("refused", refusal_reason="not_found"))
    flags = [m.question_flagged for m in await store.history(ALICE, chat)]
    assert flags == [False, True, False]


async def test_only_the_title_given_is_dropped() -> None:
    store = FakeConversations()
    chat = await store.create(ALICE, AUTOMATIC)
    stranger = Requester(ALICE.org_id, uuid.uuid4())
    assert not await store.drop_title(stranger, chat, AUTOMATIC)
    assert await store.drop_title(ALICE, chat, AUTOMATIC)
    assert not await store.drop_title(ALICE, chat, AUTOMATIC)
    assert await store.rename(ALICE, chat, MaskedText("My leave"))
    assert not await store.drop_title(ALICE, chat, AUTOMATIC)
    assert [c.title for c in await store.recent(ALICE)] == [MaskedText("My leave")]
    with pytest.raises(TypeError, match="MaskedText"):
        await store.drop_title(ALICE, chat, "My leave")  # type: ignore[arg-type] - guard under test
