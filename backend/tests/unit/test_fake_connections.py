"""The in-memory `ConnectionStore` keeps migration 0017's rules (same scenarios as Postgres)."""

from __future__ import annotations

import pickle
import uuid
from collections.abc import Awaitable, Callable

import pytest

from tests.connection_contract import SCENARIOS, World
from utinix.vault.fakes import FakeConnectionStore
from utinix.vault.ports import Caller, Secret


async def fake_world() -> World:
    store = FakeConnectionStore()
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    admin = Caller(org_a, uuid.uuid4(), frozenset({"platform_admin"}))
    carol_admin = Caller(org_b, uuid.uuid4(), frozenset({"platform_admin"}))
    return World(
        api=store,
        worker=store,
        alice=Caller(org_a, uuid.uuid4()),
        bob=Caller(org_a, uuid.uuid4()),
        admin=admin,
        auditor=Caller(org_a, uuid.uuid4(), frozenset({"security_admin"})),
        carol=Caller(org_b, carol_admin.user_id),
        connector_a=await store.add_connector(admin, "sharepoint", "SharePoint", "oauth_api"),
        connector_b=await store.add_connector(carol_admin, "sharepoint", "SharePoint", "oauth_api"),
    )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_fake_keeps_the_contract(scenario: Callable[[World], Awaitable[None]]) -> None:
    await scenario(await fake_world())


def test_secret_never_prints_or_pickles() -> None:
    secret = Secret("ya29.value")
    assert "ya29" not in repr(secret) + str(secret) + f"{secret}"
    assert secret.reveal() == "ya29.value"
    with pytest.raises(TypeError):
        pickle.dumps(secret)
    with pytest.raises(ValueError, match="empty"):
        Secret("")
