"""The in-memory `ToolPolicyStore` keeps migration 0018's rules (same scenarios as Postgres)."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from uuid import UUID

import pytest

from tests.tool_policy_contract import SCENARIOS, World
from utinix.vault.fakes import FakeToolPolicyStore
from utinix.vault.ports import Caller


def fake_world() -> World:
    store = FakeToolPolicyStore()
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    connector_a, connector_b = uuid.uuid4(), uuid.uuid4()
    store.add_connector(org_a, connector_a)
    store.add_connector(org_b, connector_b)

    async def switch_off(connector: UUID) -> None:
        org, _ = store.connectors[connector]
        store.add_connector(org, connector, enabled=False)

    return World(
        store=store,
        worker=store,
        alice=Caller(org_a, uuid.uuid4()),
        bob=Caller(org_a, uuid.uuid4()),
        admin=Caller(org_a, uuid.uuid4(), frozenset({"platform_admin"})),
        security=Caller(org_a, uuid.uuid4(), frozenset({"security_admin"})),
        carol=Caller(org_b, uuid.uuid4(), frozenset({"platform_admin"})),
        connector_a=connector_a,
        connector_b=connector_b,
        switch_off=switch_off,
    )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_fake_keeps_the_contract(scenario: Callable[[World], Awaitable[None]]) -> None:
    await scenario(fake_world())
