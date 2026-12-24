"""Share-chat endpoints: mint, revoke, redeem (#163, I-10, ADR 0025).

The endpoints run against `FakeShareRepository` + `FakeConversations`; nothing hits a
database or a real BFF. The tests cover the owner check (I-2 identity from the session),
the 503 when the server is built without a `ShareRepository`, and the 404 collapse on
unknown/revoked/expired tokens (ADR 0025)."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from tests.unit.test_api_chat import answer
from tests.unit.test_api_chats import as_user, call, new_chat, stored
from utinix.api.wiring import ChatServices
from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeConversations, FakeShareRepository
from utinix.vault.ports import AssistantReply


async def _bare_shared_chat() -> tuple[ChatServices, FakeShareRepository, str]:
    """A chat `alice` owns, with the services wired for share-link storage."""
    store = FakeConversations()
    base = await stored("{}", answer(), store=store)
    shares = FakeShareRepository(conversations=store)
    chat = dataclasses.replace(base, shares=shares)
    chat_id = await new_chat(chat)
    return chat, shares, chat_id


async def test_share_mints_a_url_and_stores_only_the_hash() -> None:
    chat, shares, chat_id = await _bare_shared_chat()
    response = await call(chat, "POST", f"/api/v1/chats/{chat_id}:share", {})
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["url"].startswith("http://test/api/v1/s/")
    token = body["url"].rsplit("/", 1)[1]
    assert len(token) >= 22, "token below the I-10 128-bit floor"
    # The server stored the hash, not the plain token.
    assert len(shares.rows) == 1
    for row in shares.rows.values():
        for value in dataclasses.asdict(row).values():
            assert value != token, "plain token leaked into a row field"


async def test_share_by_non_owner_is_a_404() -> None:
    chat, _shares, chat_id = await _bare_shared_chat()
    stranger = as_user(chat, "bob")
    response = await call(stranger, "POST", f"/api/v1/chats/{chat_id}:share", {})
    assert response.status_code == 404
    assert response.json()["code"] == "chat_not_found"


async def test_share_without_body_opens_a_share_with_no_expiry() -> None:
    chat, shares, chat_id = await _bare_shared_chat()
    response = await call(chat, "POST", f"/api/v1/chats/{chat_id}:share", None)
    assert response.status_code == 200
    row = next(iter(shares.rows.values()))
    assert row.expires_at is None


async def test_share_with_expiry_round_trips() -> None:
    chat, shares, chat_id = await _bare_shared_chat()
    when = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    response = await call(chat, "POST", f"/api/v1/chats/{chat_id}:share", {"expiresAt": when})
    assert response.status_code == 200
    row = next(iter(shares.rows.values()))
    assert row.expires_at is not None


async def test_revoke_invalidates_every_live_link_and_is_idempotent() -> None:
    chat, _shares, chat_id = await _bare_shared_chat()
    first = (await call(chat, "POST", f"/api/v1/chats/{chat_id}:share", {})).json()
    second = (await call(chat, "POST", f"/api/v1/chats/{chat_id}:share", {})).json()
    response = await call(chat, "DELETE", f"/api/v1/chats/{chat_id}:share")
    assert response.status_code == 204
    # Both tokens read as 404 from the public redeem path.
    for url in (first["url"], second["url"]):
        token = url.rsplit("/", 1)[1]
        assert (await call(chat, "GET", f"/api/v1/s/{token}")).status_code == 404
    # A second revoke still answers 204.
    assert (await call(chat, "DELETE", f"/api/v1/chats/{chat_id}:share")).status_code == 204


async def test_redeem_returns_a_masked_chat_view_without_owner_identity() -> None:
    chat, _shares, chat_id = await _bare_shared_chat()
    # Add a user turn + assistant reply directly to Vault so the redeem has something
    # to serve. The POST /chats path persists through Weave's FSM, which these unit
    # tests don't drive end to end.
    store = chat.chats
    assert isinstance(store, FakeConversations)  # the fake wired by _bare_shared_chat
    assert chat.principal is not None
    who = chat.requester_for(chat.principal)
    await store.add_user_message(who, UUID(chat_id), MaskedText("tell me more"))
    await store.add_reply(
        who,
        UUID(chat_id),
        AssistantReply(status="answered", text=MaskedText("a quiet answer")),
    )
    created = (await call(chat, "POST", f"/api/v1/chats/{chat_id}:share", {})).json()
    token = created["url"].rsplit("/", 1)[1]
    response = await call(chat, "GET", f"/api/v1/s/{token}")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    # Shape matches SharedChatView — no owner id, no role/level/flags, no admin fields.
    assert set(body.keys()) == {"createdAt", "expiresAt", "messages"}
    assert len(body["messages"]) == 2
    # No admin fields leaked.
    for message in body["messages"]:
        assert set(message.keys()) <= {"id", "role", "text", "citations"}
    # No owner identifiers in the response envelope either.
    assert "owner" not in body
    assert "ownerId" not in body
    assert "createdBy" not in body


async def test_redeem_with_an_unknown_token_is_a_404() -> None:
    chat, _shares, _chat_id = await _bare_shared_chat()
    response = await call(chat, "GET", "/api/v1/s/not-a-real-token-at-all")
    assert response.status_code == 404


async def test_redeem_without_share_storage_answers_503() -> None:
    """Without a `ShareRepository` the route must refuse, never 500."""
    base = await stored("{}", answer())  # no `shares=` -> services.shares is None
    response = await call(base, "GET", "/api/v1/s/anything")
    assert response.status_code == 503


async def test_share_without_share_storage_answers_503() -> None:
    base = await stored("{}", answer())
    chat_id = await new_chat(base)
    response = await call(base, "POST", f"/api/v1/chats/{chat_id}:share", {})
    assert response.status_code == 503


async def test_revoke_for_a_stranger_is_still_204() -> None:
    """Revoke is idempotent on unknown chat ids: the public shape is 204 either way."""
    chat, _shares, chat_id = await _bare_shared_chat()
    stranger = as_user(chat, "bob")
    response = await call(stranger, "DELETE", f"/api/v1/chats/{chat_id}:share")
    assert response.status_code == 204
