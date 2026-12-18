"""Chat and Message repositories against Postgres: own rows only, MaskedText only (I-6)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault import api as vault
from utinix.vault.ports import AssistantReply, NewCitation, Requester

pytestmark = pytest.mark.integration


def person() -> Requester:
    return Requester(org_id=uuid.uuid4(), user_id=uuid.uuid4())


async def test_a_full_chat_round_trip(api_engine: AsyncEngine) -> None:
    chats = vault.create_chat_repository(api_engine)
    messages = vault.create_message_repository(api_engine)
    alice = person()
    chat = await chats.create(alice, MaskedText("Leave question"))
    asked = await messages.add_user_message(alice, chat, MaskedText("How many leave days?"))
    cite = NewCitation(uuid.uuid4(), uuid.uuid4(), "Staff get 30 days of earned leave.")
    answered = await messages.add_reply(
        alice, chat, AssistantReply("answered", MaskedText("30 days [1]"), citations=[cite])
    )
    await messages.rate(alice, answered, "down", reason="wrong_answer", comment=MaskedText("old"))
    await messages.rate(alice, answered, "up")  # changing your mind updates the same rating
    history = await messages.history(alice, chat)
    assert [m.ref for m in history] == [asked, answered]
    assert history[0].text == MaskedText("How many leave days?")
    assert history[1].citations == (cite,)
    recent = await chats.recent(alice)
    assert [c.id for c in recent] == [chat]
    found = await chats.get(alice, chat)
    assert found is not None
    assert found.title == MaskedText("Leave question")
    assert await chats.pin(alice, chat, True)
    assert await chats.delete(alice, chat)
    assert await chats.recent(alice) == []
    assert await chats.get(alice, chat) is None


async def test_other_people_and_orgs_see_nothing(api_engine: AsyncEngine) -> None:
    chats = vault.create_chat_repository(api_engine)
    messages = vault.create_message_repository(api_engine)
    alice, bob = person(), person()
    same_org_bob = Requester(alice.org_id, bob.user_id)
    chat = await chats.create(alice, MaskedText("Mine"))
    ref = await messages.add_user_message(alice, chat, MaskedText("private"))
    for intruder in (bob, same_org_bob):
        assert await chats.recent(intruder) == []
        assert await chats.get(intruder, chat) is None
        assert await messages.history(intruder, chat) == []
        assert not await chats.rename(intruder, chat, MaskedText("taken"))
        with pytest.raises(LookupError):
            await messages.add_user_message(intruder, chat, MaskedText("hello"))
        with pytest.raises(LookupError):
            await messages.rate(intruder, ref, "up")


async def test_plain_strings_and_bad_replies_are_refused(api_engine: AsyncEngine) -> None:
    chats = vault.create_chat_repository(api_engine)
    messages = vault.create_message_repository(api_engine)
    alice = person()
    chat = await chats.create(alice)
    with pytest.raises(TypeError, match="MaskedText"):
        await messages.add_user_message(alice, chat, "raw Aadhaar 1234 5678 9012")  # type: ignore[arg-type] - the guard under test
    with pytest.raises(ValueError, match="refusal needs a reason"):
        AssistantReply("refused")
    refused = AssistantReply("refused", refusal_reason="no_permission")
    await messages.add_reply(alice, chat, refused)
    with pytest.raises(ValueError, match="code"):
        await messages.rate(alice, (await messages.history(alice, chat))[0].ref, "down",
                            reason="It was wrong")  # fmt: skip
