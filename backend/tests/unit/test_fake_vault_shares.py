"""`FakeShareRepository`: 256-bit tokens, hashed storage, owner-only revoke (I-10, ADR 0025)."""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeConversations, FakeShareRepository
from utinix.vault.ports import Requester


@pytest.fixture
def alice() -> Requester:
    return Requester(org_id=uuid.uuid4(), user_id=uuid.uuid4())


@pytest.fixture
def bob(alice: Requester) -> Requester:
    return Requester(org_id=alice.org_id, user_id=uuid.uuid4())


@pytest.fixture
def conv() -> FakeConversations:
    return FakeConversations()


@pytest.fixture
def shares(conv: FakeConversations) -> FakeShareRepository:
    # A deterministic clock lets us assert expiry without sleep.
    fixed = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    return FakeShareRepository(conversations=conv, clock=lambda: fixed)


async def test_create_returns_a_token_with_at_least_128_bits(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hello"))
    token = await shares.create(alice, chat_id)
    # `secrets.token_urlsafe(32)` -> 43 urlsafe chars == 256 bits (I-10 floor is 128).
    assert len(token) >= 22, "token below the I-10 floor (128 bits ~= 22 urlsafe chars)"
    # Decodes cleanly as urlsafe base64 (with padding fixed).
    pad = "=" * (-len(token) % 4)
    assert base64.urlsafe_b64decode(token + pad)


async def test_create_stores_the_hash_not_the_plain_token(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hello"))
    token = await shares.create(alice, chat_id)
    # Row is keyed by the sha256 of the token, and no row carries the plain token.
    stored_key, stored_row = next(iter(shares.rows.items()))
    assert stored_key == hashlib.sha256(token.encode("utf-8")).digest()
    for value in vars(stored_row).values():
        assert value != token, "plain token leaked into a row field"


async def test_create_by_non_owner_raises_lookuperror(
    alice: Requester, bob: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hello"))
    with pytest.raises(LookupError):
        await shares.create(bob, chat_id)
    # Nothing landed.
    assert shares.rows == {}


async def test_resolve_round_trips_a_live_token(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hi"))
    token = await shares.create(alice, chat_id)
    view = await shares.resolve(token)
    assert view is not None
    assert view.chat_id == chat_id
    assert view.created_by == alice.user_id


async def test_resolve_unknown_token_returns_none(shares: FakeShareRepository) -> None:
    assert await shares.resolve("not-a-real-token-at-all") is None


async def test_revoke_invalidates_the_link(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hi"))
    token = await shares.create(alice, chat_id)
    marked = await shares.revoke(alice, chat_id)
    assert marked == 1
    assert await shares.resolve(token) is None


async def test_revoke_is_idempotent(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hi"))
    await shares.create(alice, chat_id)
    assert await shares.revoke(alice, chat_id) == 1
    assert await shares.revoke(alice, chat_id) == 0  # second call: nothing live


async def test_revoke_keeps_the_hash_for_the_audit_window(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    """I-11: a revoked row stays for 180 days so forensics can still identify which link
    was redeemed. The fake keeps the hash intact — only `revoked_at` is set."""
    chat_id = await conv.create(alice, MaskedText("Hi"))
    token = await shares.create(alice, chat_id)
    key = hashlib.sha256(token.encode("utf-8")).digest()
    await shares.revoke(alice, chat_id)
    row = shares.rows[key]
    assert row.token_hash == key
    assert row.revoked_at is not None


async def test_revoke_by_non_owner_returns_zero(
    alice: Requester, bob: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hi"))
    token = await shares.create(alice, chat_id)
    marked = await shares.revoke(bob, chat_id)
    assert marked == 0
    # Share is still live for Alice.
    assert await shares.resolve(token) is not None


async def test_expiry_resolves_as_none_after_the_boundary(
    alice: Requester, conv: FakeConversations
) -> None:
    """A token past `expires_at` behaves like a revoked one: `None`."""
    at = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    now = {"t": at}
    conv = FakeConversations()
    shares = FakeShareRepository(conversations=conv, clock=lambda: now["t"])
    chat_id = await conv.create(alice, MaskedText("Hi"))
    token = await shares.create(alice, chat_id, expires_at=at + timedelta(hours=1))
    assert await shares.resolve(token) is not None
    now["t"] = at + timedelta(hours=1, seconds=1)
    assert await shares.resolve(token) is None


async def test_expires_at_must_be_timezone_aware(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hi"))
    naive = datetime(2027, 1, 1)  # noqa: DTZ001 -- naive on purpose; the test asserts it's refused
    with pytest.raises(ValueError, match="timezone-aware"):
        await shares.create(alice, chat_id, expires_at=naive)


async def test_two_creates_produce_distinct_tokens(
    alice: Requester, conv: FakeConversations, shares: FakeShareRepository
) -> None:
    chat_id = await conv.create(alice, MaskedText("Hi"))
    a = await shares.create(alice, chat_id)
    b = await shares.create(alice, chat_id)
    assert a != b
    # Both resolve to the same chat while both are live.
    view_a = await shares.resolve(a)
    view_b = await shares.resolve(b)
    assert view_a is not None
    assert view_b is not None
    assert view_a.chat_id == chat_id
    assert view_b.chat_id == chat_id
    # Revoke clears both.
    assert await shares.revoke(alice, chat_id) == 2
