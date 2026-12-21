"""What every `ToolPolicyStore` must do (#268). The fake and Postgres run the same scenarios so
they cannot drift: `tests/unit/test_fake_tool_policy.py` and, on Postgres,
`tests/integration/test_tool_policy_store.py` (which also runs the leak probe)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import pytest

from utinix.vault.ports import Caller, ToolPolicyStore

TOOL = "search_files"


@dataclass(frozen=True)
class World:
    """Two orgs. A has alice, bob, a platform admin and a security admin; B has carol.
    Each org has one connector; `switch_off` turns org A's off (an admin in the console)."""

    store: ToolPolicyStore  # people (utinix_api)
    worker: ToolPolicyStore  # agents acting for the org (utinix_worker)
    alice: Caller
    bob: Caller
    admin: Caller
    security: Caller
    carol: Caller
    connector_a: UUID
    connector_b: UUID
    switch_off: Callable[[UUID], Awaitable[None]]

    def worker_of(self, who: Caller) -> Caller:
        return Caller(who.org_id, None)


async def nothing_set_is_none(w: World) -> None:
    assert await w.store.policy(w.alice, w.connector_a, TOOL) is None
    assert await w.store.policies(w.alice, w.connector_a) == {}


async def a_person_sets_changes_and_clears_their_own(w: World) -> None:
    await w.store.set_policy(w.alice, w.connector_a, TOOL, "always")
    assert await w.store.policy(w.alice, w.connector_a, TOOL) == "always"
    await w.store.set_policy(w.alice, w.connector_a, TOOL, "ask")
    assert await w.store.policy(w.alice, w.connector_a, TOOL) == "ask"
    await w.store.set_policy(w.alice, w.connector_a, "sites.read", "blocked")
    assert await w.store.policies(w.alice, w.connector_a) == {
        TOOL: "ask",
        "sites.read": "blocked",
    }
    assert await w.store.clear_policy(w.alice, w.connector_a, TOOL)
    assert not await w.store.clear_policy(w.alice, w.connector_a, TOOL)
    assert await w.store.policy(w.alice, w.connector_a, TOOL) is None


async def settings_are_personal(w: World) -> None:
    await w.store.set_policy(w.alice, w.connector_a, TOOL, "always")
    assert await w.store.policy(w.bob, w.connector_a, TOOL) is None
    assert await w.store.policies(w.bob, w.connector_a) == {}
    assert not await w.store.clear_policy(w.bob, w.connector_a, TOOL)
    # An admin's role blocks tools for everyone; it does not reveal anyone's preferences.
    assert await w.store.policy(w.admin, w.connector_a, TOOL) is None
    assert await w.store.policy(w.worker_of(w.alice), w.connector_a, TOOL) is None
    assert await w.store.policy(w.alice, w.connector_a, TOOL) == "always"


async def an_admin_block_wins_and_lifts(w: World) -> None:
    await w.store.set_policy(w.alice, w.connector_a, TOOL, "always")
    await w.store.block_for_org(w.security, w.connector_a, TOOL)
    await w.store.block_for_org(w.admin, w.connector_a, TOOL)  # idempotent
    for who in (w.alice, w.bob, w.admin):
        assert await w.store.policy(who, w.connector_a, TOOL) == "blockedByAdmin"
    assert await w.worker.policy(w.worker_of(w.alice), w.connector_a, TOOL) == "blockedByAdmin"
    assert await w.store.policies(w.bob, w.connector_a) == {TOOL: "blockedByAdmin"}
    # The person may still change their own setting; the block keeps winning.
    await w.store.set_policy(w.alice, w.connector_a, TOOL, "ask")
    assert await w.store.policy(w.alice, w.connector_a, TOOL) == "blockedByAdmin"
    assert await w.store.unblock_for_org(w.admin, w.connector_a, TOOL)
    assert not await w.store.unblock_for_org(w.admin, w.connector_a, TOOL)
    assert await w.store.policy(w.alice, w.connector_a, TOOL) == "ask"
    assert await w.store.policy(w.bob, w.connector_a, TOOL) is None


async def only_admins_block(w: World) -> None:
    with pytest.raises(PermissionError):
        await w.store.block_for_org(w.alice, w.connector_a, TOOL)
    with pytest.raises(PermissionError):
        await w.store.unblock_for_org(w.alice, w.connector_a, TOOL)
    with pytest.raises(PermissionError):
        await w.worker.block_for_org(w.worker_of(w.alice), w.connector_a, TOOL)
    with pytest.raises(PermissionError):
        await w.worker.set_policy(w.worker_of(w.alice), w.connector_a, TOOL, "always")
    assert await w.store.policy(w.bob, w.connector_a, TOOL) is None


async def a_switched_off_connector_is_blocked(w: World) -> None:
    await w.store.set_policy(w.alice, w.connector_a, TOOL, "always")
    await w.switch_off(w.connector_a)
    assert await w.store.policy(w.alice, w.connector_a, TOOL) == "blockedByAdmin"
    assert await w.store.policy(w.bob, w.connector_a, "anything") == "blockedByAdmin"
    assert await w.store.policies(w.alice, w.connector_a) == {TOOL: "blockedByAdmin"}
    with pytest.raises(ValueError, match="connector"):
        await w.store.set_policy(w.bob, w.connector_a, TOOL, "always")


async def never_across_orgs(w: World) -> None:
    await w.store.set_policy(w.alice, w.connector_a, TOOL, "always")
    await w.store.block_for_org(w.admin, w.connector_a, "sites.read")
    # Another org's connector does not exist for the caller: no policy, nothing to set.
    assert await w.store.policy(w.carol, w.connector_a, TOOL) is None
    assert await w.store.policy(w.carol, w.connector_a, "sites.read") is None
    assert await w.store.policies(w.carol, w.connector_a) == {}
    with pytest.raises(ValueError, match="connector"):
        await w.store.set_policy(w.carol, w.connector_a, TOOL, "always")
    with pytest.raises(ValueError, match="connector"):
        await w.store.block_for_org(w.admin, w.connector_b, TOOL)
    assert await w.store.policy(w.carol, w.connector_b, TOOL) is None


async def bad_input_is_refused(w: World) -> None:
    for tool in ("", "has space", "-lead", "x" * 129, "drop;table"):
        with pytest.raises(ValueError, match="tool key"):
            await w.store.set_policy(w.alice, w.connector_a, tool, "always")
        assert await w.store.policy(w.alice, w.connector_a, tool) is None
    with pytest.raises(ValueError, match="policy"):
        await w.store.set_policy(w.alice, w.connector_a, TOOL, "blockedByAdmin")  # type: ignore[arg-type] - a person cannot set the admin value
    assert await w.store.policy(w.alice, w.connector_a, TOOL) is None


SCENARIOS: list[Callable[[World], Awaitable[None]]] = [
    nothing_set_is_none,
    a_person_sets_changes_and_clears_their_own,
    settings_are_personal,
    an_admin_block_wins_and_lifts,
    only_admins_block,
    a_switched_off_connector_is_blocked,
    never_across_orgs,
    bad_input_is_refused,
]
