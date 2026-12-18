"""What every `ConnectionStore` must do (#178). The fake and Postgres run the same scenarios
so they cannot drift: `tests/unit/test_fake_connections.py` and, on Postgres (world built in
`tests/integration/connection_world.py`), `tests/integration/test_connection_store.py` and
the leak probe `tests/leak/test_connection_leaks.py`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import pytest

from utinix.vault.ports import Caller, ConnectionStore, OAuthTokens, Secret


@dataclass(frozen=True)
class World:
    """Two orgs. A has alice, bob and an admin; B has carol. Each org has one connector."""

    api: ConnectionStore  # people (utinix_api)
    worker: ConnectionStore  # Relay refresh and sync (utinix_worker)
    alice: Caller
    bob: Caller
    admin: Caller  # platform_admin in org A
    auditor: Caller  # security_admin in org A
    carol: Caller  # org B
    connector_a: UUID
    connector_b: UUID

    def worker_of(self, who: Caller) -> Caller:
        return Caller(who.org_id, None)


def tokens(tag: str, refresh: bool = True) -> OAuthTokens:
    return OAuthTokens(
        Secret(f"access-{tag}"),
        Secret(f"refresh-{tag}") if refresh else None,
        scopes=("Files.Read",),
    )


def values(t: OAuthTokens) -> tuple[str, str | None]:
    return t.access_token.reveal(), None if t.refresh_token is None else t.refresh_token.reveal()


async def connect_and_read(w: World) -> None:
    info = await w.api.connect(w.alice, w.connector_a, tokens("one"))
    assert (info.status, info.token_epoch, info.owner_user_id) == ("connected", 1, w.alice.user_id)
    got = await w.api.tokens(w.alice, info.id)
    assert got is not None
    assert (got.epoch, values(got.tokens)) == (1, ("access-one", "refresh-one"))
    by_worker = await w.worker.tokens(w.worker_of(w.alice), info.id)
    assert by_worker is not None
    assert values(by_worker.tokens) == ("access-one", "refresh-one")


async def reconnect_and_refresh_follow_the_epoch(w: World) -> None:
    first = await w.api.connect(w.alice, w.connector_a, tokens("one"))
    again = await w.api.connect(w.alice, w.connector_a, tokens("two"))
    assert (again.id, again.token_epoch) == (first.id, 2)
    relay = w.worker_of(w.alice)
    assert not await w.worker.refresh(relay, first.id, epoch=1, tokens=tokens("stale"))
    assert await w.worker.refresh(relay, first.id, epoch=2, tokens=tokens("three", refresh=False))
    got = await w.api.tokens(w.alice, first.id)
    assert got is not None
    assert values(got.tokens) == ("access-three", "refresh-two")  # refresh token kept


async def revoke_fails_closed(w: World) -> None:
    info = await w.api.connect(w.alice, w.connector_a, tokens("one"))
    held = await w.worker.tokens(w.worker_of(w.alice), info.id)
    assert held is not None
    assert await w.api.revoke(w.alice, info.id)
    assert await w.api.tokens(w.alice, info.id) is None
    assert await w.worker.tokens(w.worker_of(w.alice), info.id) is None
    after = await w.api.get(w.alice, info.id)
    assert after is not None
    assert (after.status, after.token_epoch) == ("revoked", 2)
    assert not await w.api.revoke(w.alice, info.id)
    assert not await w.worker.refresh(
        w.worker_of(w.alice), info.id, epoch=held.epoch, tokens=tokens("late")
    )
    fresh = await w.api.connect(w.alice, w.connector_a, tokens("new"))
    assert fresh.id != info.id
    assert fresh.token_epoch == 1


async def personal_connection_is_the_owners(w: World) -> None:
    info = await w.api.connect(w.alice, w.connector_a, tokens("one"))
    assert await w.api.get(w.bob, info.id) is None
    assert await w.api.tokens(w.bob, info.id) is None
    assert not await w.api.revoke(w.bob, info.id)
    assert not await w.api.refresh(w.bob, info.id, epoch=1, tokens=tokens("x"))
    assert [c.id for c in await w.api.list_connections(w.bob)] == []
    assert await w.api.get(w.auditor, info.id) is not None
    assert await w.api.revoke(w.auditor, info.id)


async def shared_connection_is_the_orgs(w: World) -> None:
    with pytest.raises(PermissionError):
        await w.api.connect(w.bob, w.connector_a, tokens("x"), shared=True)
    shared = await w.api.connect(w.admin, w.connector_a, tokens("org"), shared=True)
    assert shared.owner_user_id is None
    mine = await w.api.connect(w.bob, w.connector_a, tokens("bob"))
    assert {c.id for c in await w.api.list_connections(w.bob)} == {shared.id, mine.id}
    assert await w.api.tokens(w.bob, shared.id) is not None
    assert not await w.api.revoke(w.bob, shared.id)
    assert await w.api.revoke(w.admin, shared.id)


async def connections_never_cross_orgs(w: World) -> None:
    a = await w.api.connect(w.alice, w.connector_a, tokens("a"))
    shared = await w.api.connect(w.admin, w.connector_a, tokens("org"), shared=True)
    b = await w.api.connect(w.carol, w.connector_b, tokens("b"))
    carol_admin = Caller(w.carol.org_id, w.carol.user_id, frozenset({"platform_admin"}))
    for who, store in ((carol_admin, w.api), (w.worker_of(w.carol), w.worker)):
        assert {c.id for c in await store.list_connections(who)} == {b.id}
        for foreign in (a.id, shared.id):
            assert await store.get(who, foreign) is None
            assert await store.tokens(who, foreign) is None
            assert not await store.refresh(who, foreign, epoch=1, tokens=tokens("x"))
    assert not await w.api.revoke(carol_admin, a.id)
    with pytest.raises(ValueError, match="connector"):
        await w.api.connect(w.carol, w.connector_a, tokens("x"))


async def admin_rules_and_input_checks(w: World) -> None:
    with pytest.raises(PermissionError):
        await w.api.add_connector(w.bob, "servicenow", "ServiceNow", "mcp")
    with pytest.raises(ValueError, match="slug"):
        await w.api.add_connector(w.admin, "Not A Slug", "x", "mcp")
    with pytest.raises(ValueError, match="worker"):
        await w.worker.connect(w.worker_of(w.alice), w.connector_a, tokens("x"))
    info = await w.api.connect(w.alice, w.connector_a, tokens("one"))
    with pytest.raises(ValueError, match="worker"):
        await w.worker.revoke(w.worker_of(w.alice), info.id)
    assert "access-one" not in repr(await w.api.tokens(w.alice, info.id))


SCENARIOS: list[Callable[[World], Awaitable[None]]] = [
    connect_and_read,
    reconnect_and_refresh_follow_the_epoch,
    revoke_fails_closed,
    personal_connection_is_the_owners,
    shared_connection_is_the_orgs,
    connections_never_cross_orgs,
    admin_rules_and_input_checks,
]
