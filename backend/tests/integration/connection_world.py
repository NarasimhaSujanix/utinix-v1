"""A `World` on real Postgres for the connection contract: seeded orgs, people, connectors."""

from __future__ import annotations

import uuid
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.connection_contract import World
from utinix.vault.api import create_connection_store
from utinix.vault.internal.crypto import KeyEncryptionKey
from utinix.vault.ports import Caller


def seed_org(engine: Engine, people: int) -> tuple[UUID, list[UUID]]:
    """An org and its users, as the owner role (Keystone's directory sync does this in life)."""
    with engine.begin() as c:
        org = c.execute(
            text("INSERT INTO identity.org (name, slug) VALUES ('D', :s) RETURNING id"),
            {"s": f"org-{uuid.uuid4().hex[:8]}"},
        ).scalar_one()
        users = [
            c.execute(
                text("INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
                     "VALUES (:o, :s, 'U') RETURNING id"),
                {"o": org, "s": uuid.uuid4().hex},
            ).scalar_one()
            for _ in range(people)
        ]  # fmt: skip
    return org, users


async def postgres_world(
    migrated: Engine, api: AsyncEngine, worker: AsyncEngine, kek: KeyEncryptionKey
) -> World:
    org_a, (alice, bob, admin, auditor) = seed_org(migrated, 4)
    org_b, (carol,) = seed_org(migrated, 1)
    people = create_connection_store(api, kek)
    a_admin = Caller(org_a, admin, frozenset({"platform_admin"}))
    b_admin = Caller(org_b, carol, frozenset({"platform_admin"}))
    return World(
        api=people,
        worker=create_connection_store(worker, kek),
        alice=Caller(org_a, alice),
        bob=Caller(org_a, bob),
        admin=a_admin,
        auditor=Caller(org_a, auditor, frozenset({"security_admin"})),
        carol=Caller(org_b, carol),
        connector_a=await people.add_connector(a_admin, "sharepoint", "SharePoint", "oauth_api"),
        connector_b=await people.add_connector(b_admin, "sharepoint", "SharePoint", "oauth_api"),
    )
