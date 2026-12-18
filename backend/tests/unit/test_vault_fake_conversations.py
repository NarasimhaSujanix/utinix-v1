"""FakeConversations follows the same rules as the Postgres adapters."""

from __future__ import annotations

import uuid

import pytest

from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeConversations
from utinix.vault.ports import AssistantReply, ChatRepository, MessageRepository, Requester


async def test_fake_is_both_ports_and_keeps_chats_private() -> None:
    fake = FakeConversations()
    chats: ChatRepository = fake
    messages: MessageRepository = fake
    alice = Requester(uuid.uuid4(), uuid.uuid4())
    bob = Requester(alice.org_id, uuid.uuid4())
    chat = await chats.create(alice, MaskedText("Leave"))
    ref = await messages.add_reply(alice, chat, AssistantReply("answered", MaskedText("30 days")))
    await messages.rate(alice, ref, "up")
    assert [c.id for c in await chats.recent(alice)] == [chat]
    assert await chats.recent(bob) == []
    assert (await chats.get(alice, chat)) is not None
    assert await chats.get(bob, chat) is None
    assert await messages.history(bob, chat) == []
    with pytest.raises(LookupError):
        await messages.add_user_message(bob, chat, MaskedText("hi"))
    with pytest.raises(TypeError, match="MaskedText"):
        await messages.add_user_message(alice, chat, "raw")  # type: ignore[arg-type] - the guard under test
