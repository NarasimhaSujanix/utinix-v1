"""The connector tool-call gate: allow / ask / deny, fail-closed (issue #170, ADR 0021).

Exercised against Vault's real `FakeConnectionStore` and `FakeToolPolicyStore`, so revoke,
epoch and effective-policy behaviour (admin precedence, cross-org, fail-closed) match
production (migrations 0017/0018, #268).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from utinix.conduit.internal.tool_gate import ToolGate
from utinix.conduit.ports import ConnectionInfo, ToolCall, ToolDenyReason, ToolPolicy
from utinix.vault.fakes import FakeConnectionStore, FakeToolPolicyStore
from utinix.vault.ports import Caller as ConnectionCaller
from utinix.vault.ports import OAuthTokens, Secret

ORG = uuid.uuid4()
ADMIN = ConnectionCaller(org_id=ORG, user_id=uuid.uuid4(), roles=frozenset({"platform_admin"}))
USER = ConnectionCaller(org_id=ORG, user_id=uuid.uuid4(), roles=frozenset())


def _tokens() -> OAuthTokens:
    return OAuthTokens(access_token=Secret("at-xyz"))


async def _connected(
    store: FakeConnectionStore, policy: FakeToolPolicyStore
) -> tuple[uuid.UUID, uuid.UUID]:
    """A live connection owned by USER, with its connector known to both stores.

    Returns (connector_id, connection_id).
    """
    connector = await store.add_connector(ADMIN, "sharepoint", "SharePoint", "oauth_api")
    policy.add_connector(ORG, connector, enabled=True)
    info = await store.connect(USER, connector, _tokens())
    return connector, info.id


@dataclass
class _AlwaysPolicy:
    """A policy lookup that allows every tool, to isolate the connection-state checks."""

    async def policy(
        self, caller: ConnectionCaller, connector_id: uuid.UUID, tool: str
    ) -> ToolPolicy:
        del caller, connector_id, tool
        return "always"


@pytest.fixture
def store() -> FakeConnectionStore:
    return FakeConnectionStore()


@pytest.fixture
def policy() -> FakeToolPolicyStore:
    return FakeToolPolicyStore()


def gate(policy: FakeToolPolicyStore, store: FakeConnectionStore) -> ToolGate:
    return ToolGate(policy, store)


# ------------------------------------------------------------------ allow / ask


async def test_always_on_a_live_connection_allows(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    await policy.set_policy(USER, connector, "search", "always")

    result = await gate(policy, store).check(USER, ToolCall(connector, conn, "search"))

    assert result.decision == "allow"
    assert result.reason is None
    assert result.epoch == 1
    assert result.allowed


async def test_ask_on_a_live_connection_asks(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    await policy.set_policy(USER, connector, "upload_file", "ask")

    result = await gate(policy, store).check(USER, ToolCall(connector, conn, "upload_file"))

    assert result.decision == "ask"
    assert not result.allowed
    assert result.epoch == 1


# ------------------------------------------------------------------ policy denials (no lookup)


@pytest.mark.parametrize("reason", ["blocked", "blocked_by_admin"])
async def test_blocked_policies_deny_before_touching_the_connection(
    policy: FakeToolPolicyStore,
    store: FakeConnectionStore,
    reason: ToolDenyReason,
) -> None:
    connector, conn = await _connected(store, policy)
    if reason == "blocked_by_admin":
        await policy.block_for_org(ADMIN, connector, "send")  # org-wide, no one overrides
    else:
        await policy.set_policy(USER, connector, "send", "blocked")  # the user's own block

    result = await gate(policy, store).check(USER, ToolCall(connector, conn, "send"))

    assert result.decision == "deny"
    assert result.reason == reason


async def test_admin_block_wins_over_the_users_own_setting(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    await policy.set_policy(USER, connector, "send", "always")  # the user said allow
    await policy.block_for_org(ADMIN, connector, "send")  # an admin blocks it anyway

    result = await gate(policy, store).check(USER, ToolCall(connector, conn, "send"))

    assert (result.decision, result.reason) == ("deny", "blocked_by_admin")


async def test_unknown_policy_fails_closed(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)  # nothing set for "search"

    result = await gate(policy, store).check(USER, ToolCall(connector, conn, "search"))

    assert result.decision == "deny"
    assert result.reason == "policy_unavailable"


async def test_connector_from_another_org_fails_closed(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    await policy.set_policy(USER, connector, "search", "always")
    outsider = ConnectionCaller(org_id=uuid.uuid4(), user_id=uuid.uuid4(), roles=frozenset())

    result = await gate(policy, store).check(outsider, ToolCall(connector, conn, "search"))

    assert (result.decision, result.reason) == ("deny", "policy_unavailable")


async def test_policy_store_outage_fails_closed(store: FakeConnectionStore) -> None:
    @dataclass
    class _BrokenPolicy:
        async def policy(
            self, caller: ConnectionCaller, connector_id: uuid.UUID, tool: str
        ) -> ToolPolicy | None:
            del caller, connector_id, tool
            raise ConnectionError("policy store down")

    result = await ToolGate(_BrokenPolicy(), store).check(
        USER, ToolCall(uuid.uuid4(), uuid.uuid4(), "search")
    )

    assert (result.decision, result.reason) == ("deny", "policy_unavailable")


# ------------------------------------------------------------------ connection state


async def test_missing_connection_is_not_found(store: FakeConnectionStore) -> None:
    connector = await store.add_connector(ADMIN, "sharepoint", "SharePoint", "oauth_api")

    result = await ToolGate(_AlwaysPolicy(), store).check(
        USER, ToolCall(connector, uuid.uuid4(), "search")
    )

    assert (result.decision, result.reason) == ("deny", "not_found")


async def test_connection_invisible_to_another_user_is_not_found(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    other = ConnectionCaller(org_id=ORG, user_id=uuid.uuid4(), roles=frozenset())
    call = ToolCall(connector, conn, "search")

    result = await ToolGate(_AlwaysPolicy(), store).check(other, call)

    assert (result.decision, result.reason) == ("deny", "not_found")


async def test_revoked_connection_denies(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    assert await store.revoke(USER, conn)

    result = await ToolGate(_AlwaysPolicy(), store).check(USER, ToolCall(connector, conn, "search"))

    assert result.decision == "deny"
    assert result.reason == "revoked"


async def test_non_connected_status_denies() -> None:
    connector, conn = uuid.uuid4(), uuid.uuid4()

    @dataclass
    class _Expired:
        async def get(self, caller: ConnectionCaller, connection_id: uuid.UUID) -> ConnectionInfo:
            del caller
            return ConnectionInfo(
                id=connection_id,
                connector_id=connector,
                owner_user_id=USER.user_id,
                status="expired",
                token_epoch=2,
                access_expires_at=None,
                scopes=(),
                connected_at=datetime.now(UTC),
            )

    result = await ToolGate(_AlwaysPolicy(), _Expired()).check(
        USER, ToolCall(connector, conn, "search")
    )

    assert result.decision == "deny"
    assert result.reason == "not_connected"
    assert result.epoch == 2


# ------------------------------------------------------------------ epoch (revoke-in-flight)


async def test_stale_epoch_denies(policy: FakeToolPolicyStore, store: FakeConnectionStore) -> None:
    connector, conn = await _connected(store, policy)  # epoch 1
    await store.connect(USER, connector, _tokens())  # reconnect -> epoch 2

    result = await ToolGate(_AlwaysPolicy(), store).check(
        USER, ToolCall(connector, conn, "search", epoch=1)
    )

    assert result.decision == "deny"
    assert result.reason == "epoch_stale"
    assert result.epoch == 2


async def test_matching_epoch_allows(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)  # epoch 1

    result = await ToolGate(_AlwaysPolicy(), store).check(
        USER, ToolCall(connector, conn, "search", epoch=1)
    )

    assert result.decision == "allow"


async def test_no_epoch_given_skips_the_epoch_check(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    await store.connect(USER, connector, _tokens())  # epoch 2

    result = await ToolGate(_AlwaysPolicy(), store).check(USER, ToolCall(connector, conn, "search"))

    assert result.decision == "allow"
    assert result.epoch == 2


# ------------------------------------------------------------------ connection-store outage


async def test_connection_store_outage_fails_closed() -> None:
    @dataclass
    class _Broken:
        async def get(self, caller: ConnectionCaller, connection_id: uuid.UUID) -> ConnectionInfo:
            del caller, connection_id
            raise ConnectionError("connection store down")

    result = await ToolGate(_AlwaysPolicy(), _Broken()).check(
        USER, ToolCall(uuid.uuid4(), uuid.uuid4(), "search")
    )

    assert (result.decision, result.reason) == ("deny", "unavailable")


# ------------------------------------------------------------------ connection ownership (#451)


async def test_a_connection_to_another_connector_is_denied(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    """The call's connector policy says `always`, but the connection belongs to a connector
    where the tool is blocked: the gate must not apply connector A's policy to connector B's
    connection."""
    allowed, _ = await _connected(store, policy)
    other = await store.add_connector(ADMIN, "jira", "Jira", "oauth_api")
    policy.add_connector(ORG, other, enabled=True)
    other_conn = await store.connect(USER, other, _tokens())
    await policy.set_policy(USER, allowed, "search", "always")
    await policy.set_policy(USER, other, "search", "blocked")

    result = await gate(policy, store).check(USER, ToolCall(allowed, other_conn.id, "search"))

    assert result.decision == "deny"
    assert result.reason == "connection_mismatch"


async def test_an_admin_cannot_use_a_colleagues_personal_connection(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    """Admins can *see* personal connections (RLS), but acting with one would use the
    colleague's OAuth token: impersonation (I-2). Reported as not_found, revealing nothing."""
    connector, conn = await _connected(store, policy)
    await policy.set_policy(ADMIN, connector, "search", "always")
    assert await store.get(ADMIN, conn) is not None  # visible to the admin

    result = await gate(policy, store).check(ADMIN, ToolCall(connector, conn, "search"))

    assert result.decision == "deny"
    assert result.reason == "not_found"


async def test_the_owner_can_still_use_their_personal_connection(
    policy: FakeToolPolicyStore, store: FakeConnectionStore
) -> None:
    connector, conn = await _connected(store, policy)
    await policy.set_policy(USER, connector, "search", "always")

    result = await gate(policy, store).check(USER, ToolCall(connector, conn, "search"))

    assert result.decision == "allow"


async def test_an_organisation_connection_is_usable_by_anyone_who_sees_it() -> None:
    info = ConnectionInfo(
        id=uuid.uuid4(),
        connector_id=uuid.uuid4(),
        owner_user_id=None,  # shared by the organisation
        status="connected",
        token_epoch=1,
        access_expires_at=None,
        scopes=(),
        connected_at=datetime.now(UTC),
    )

    @dataclass
    class _One:
        async def get(self, caller: ConnectionCaller, connection_id: uuid.UUID) -> ConnectionInfo:
            del caller, connection_id
            return info

    result = await ToolGate(_AlwaysPolicy(), _One()).check(
        USER, ToolCall(info.connector_id, info.id, "search")
    )

    assert result.decision == "allow"
