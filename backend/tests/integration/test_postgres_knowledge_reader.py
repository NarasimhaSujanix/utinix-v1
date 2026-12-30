"""The collections an employee may read in chat, on real Postgres (migration 0033, I-5).

The API login reads under the caller's organisation and groups; row-level security is the
authority. A collection is visible when its audience overlaps the session's groups, and only
versions in force now are listed. Roles give no extra reach here.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import (
    create_chunk_repository,
    create_collection_admin,
    create_knowledge_intake,
    create_knowledge_reader,
)
from utinix.vault.ports import Caller, NewChunk, NewCollection

pytestmark = pytest.mark.integration

DENSE = [1.0] + [0.0] * 1023


def sha(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


@dataclass(frozen=True)
class World:
    api: AsyncEngine
    worker: AsyncEngine
    root: Engine
    org_id: uuid.UUID
    owner_id: uuid.UUID

    def caller(
        self, *groups: str, roles: tuple[str, ...] = (), user: uuid.UUID | None = None
    ) -> Caller:
        return Caller(self.org_id, user or uuid.uuid4(), frozenset(roles), frozenset(groups))

    def execute(self, statement: str, **params: object) -> None:
        with self.root.begin() as conn:
            conn.execute(text(statement), params)

    async def collection(self, name: str, *audience: str) -> uuid.UUID:
        owner = Caller(self.org_id, self.owner_id, frozenset({"knowledge_owner"}))
        new = NewCollection(name=name, privacy_class="ORG", audience=audience)
        return (await create_collection_admin(self.api).create(owner, new)).id

    async def publish(
        self, collection_id: uuid.UUID, title: str, effective_from: datetime
    ) -> uuid.UUID:
        document = await create_knowledge_intake(self.worker, self.org_id).family_document(
            collection_id, title, title
        )
        await self.republish(document, title, effective_from)
        return document

    async def republish(self, document: uuid.UUID, content: str, effective_from: datetime) -> None:
        await create_chunk_repository(self.worker).publish_version(
            self.org_id,
            document,
            [NewChunk(content, DENSE, frozenset({"billing"}), clause_key="1")],
            effective_from,
            sha256=sha(f"{document}{effective_from}"),
        )

    def draft_only(self, collection_id: uuid.UUID, title: str) -> uuid.UUID:
        document = uuid.uuid4()
        self.execute(
            "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
            "VALUES (:d, :o, :c, :t)",
            d=document,
            o=self.org_id,
            c=collection_id,
            t=title,
        )
        self.execute(
            "INSERT INTO knowledge.document_version (id, org_id, document_id, version_no, "
            "status, valid, uploaded_by) VALUES (:v, :o, :d, 1, 'draft', "
            "tstzrange(now(), NULL), :u)",
            v=uuid.uuid4(),
            o=self.org_id,
            d=document,
            u=self.owner_id,
        )
        return document


@pytest.fixture
def world(api_engine: AsyncEngine, worker_engine: AsyncEngine, migrated_engine: Engine) -> World:
    with migrated_engine.begin() as conn:
        org_id = conn.execute(
            text("INSERT INTO identity.org (name, slug) VALUES ('D', :s) RETURNING id"),
            {"s": f"kr-{uuid.uuid4().hex[:12]}"},
        ).scalar_one()
        owner = conn.execute(
            text(
                "INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
                "VALUES (:o, 'sub-owner', 'Asha Rao') RETURNING id"
            ),
            {"o": org_id},
        ).scalar_one()
        for group in ("billing", "hr", "all-staff"):
            conn.execute(
                text(
                    "INSERT INTO identity.user_group (org_id, name, source) "
                    "VALUES (:o, :n, 'local')"
                ),
                {"o": org_id, "n": group},
            )
    return World(api_engine, worker_engine, migrated_engine, org_id, owner)


async def test_a_member_sees_only_collections_whose_audience_includes_a_group(
    world: World,
) -> None:
    billing = await world.collection("Tariff orders", "billing")
    both = await world.collection("Accounts manual", "billing", "hr")
    hr = await world.collection("HR rules", "hr")
    reader = create_knowledge_reader(world.api)

    listed = await reader.collections(world.caller("billing"))

    assert [c.id for c in listed] == [both, billing]  # by name
    assert hr not in {c.id for c in await reader.collections(world.caller("billing", "x"))}
    assert await reader.collection(world.caller("billing"), hr) is None
    assert await reader.documents(world.caller("billing"), hr) is None
    found = await reader.collection(world.caller("hr"), hr)
    assert found is not None
    assert (found.name, found.owner_user_id, found.owner_name) == (
        "HR rules",
        world.owner_id,
        "Asha Rao",
    )


@pytest.mark.parametrize("roles", [(), ("knowledge_owner",), ("platform_admin",), ("auditor",)])
async def test_without_a_matching_group_nobody_sees_anything(
    world: World, roles: tuple[str, ...]
) -> None:
    tariff = await world.collection("Tariff orders", "billing")
    await world.publish(tariff, "Tariff order 2026", datetime.now(UTC) - timedelta(days=1))
    reader = create_knowledge_reader(world.api)
    for nobody in (world.caller(roles=roles), world.caller("hr", roles=roles)):
        assert await reader.collections(nobody) == []
        assert await reader.collection(nobody, tariff) is None
        assert await reader.documents(nobody, tariff) is None
    other_org = Caller(uuid.uuid4(), uuid.uuid4(), frozenset(roles), frozenset({"billing"}))
    assert await reader.collections(other_org) == []
    assert await reader.collection(other_org, tariff) is None


async def test_row_level_security_alone_hides_other_audiences(world: World) -> None:
    """The adapter's own audience test aside, the policies decide: as `utinix_api` with
    groups set, the bare tables show only the readable collection's rows, and no drafts."""
    tariff = await world.collection("Tariff orders", "billing")
    hr = await world.collection("HR rules", "hr")
    await world.publish(tariff, "Tariff order", datetime.now(UTC) - timedelta(days=1))
    await world.publish(hr, "Leave rules", datetime.now(UTC) - timedelta(days=1))
    world.draft_only(tariff, "Draft circular")
    async with world.api.begin() as conn:
        await conn.execute(
            text("SELECT ops.set_request_context(:o, :u, :g, '{}')"),
            {"o": world.org_id, "u": uuid.uuid4(), "g": ["billing"]},
        )
        collections = (await conn.execute(text("SELECT id FROM knowledge.collection"))).all()
        titles = (await conn.execute(text("SELECT title FROM knowledge.document"))).all()
        statuses = (await conn.execute(text("SELECT status FROM knowledge.document_version"))).all()
    assert [row.id for row in collections] == [tariff]
    assert sorted(row.title for row in titles) == ["Draft circular", "Tariff order"]
    assert [row.status for row in statuses] == ["effective"]


async def test_only_documents_in_force_now_are_listed_newest_first(world: World) -> None:
    tariff = await world.collection("Tariff orders", "billing")
    now = datetime.now(UTC)
    older = await world.publish(tariff, "Supply code", now - timedelta(days=30))
    revised = await world.publish(tariff, "Tariff order", now - timedelta(days=20))
    await world.republish(revised, "Tariff order, amended", now - timedelta(days=2))
    await world.publish(tariff, "Next year's order", now + timedelta(days=30))  # not yet
    world.draft_only(tariff, "Draft circular")
    reader = create_knowledge_reader(world.api)
    caller = world.caller("billing", "all-staff")

    documents = await reader.documents(caller, tariff)

    assert documents is not None
    assert [(d.id, d.title, d.version_no) for d in documents] == [
        (revised, "Tariff order", 2),
        (older, "Supply code", 1),
    ]
    assert abs(documents[0].effective_from - (now - timedelta(days=2))) < timedelta(seconds=1)
    [summary] = await reader.collections(caller)
    assert summary.documents == 2
    assert summary.updated_at == documents[0].published_at


async def test_an_archived_collection_disappears(world: World) -> None:
    tariff = await world.collection("Tariff orders", "billing")
    world.execute("UPDATE knowledge.collection SET status = 'archived' WHERE id = :c", c=tariff)
    reader = create_knowledge_reader(world.api)
    assert await reader.collections(world.caller("billing")) == []
    assert await reader.collection(world.caller("billing"), tariff) is None


async def test_an_empty_collection_counts_from_its_creation(world: World) -> None:
    tariff = await world.collection("Tariff orders", "billing")
    reader = create_knowledge_reader(world.api)
    found = await reader.collection(world.caller("billing"), tariff)
    assert found is not None
    assert found.documents == 0
    assert await reader.documents(world.caller("billing"), tariff) == []


async def test_the_admin_console_is_unchanged_for_callers_without_groups(world: World) -> None:
    """The admin store sets no groups, so the new policies add nothing to what it reads: an
    employee role still sees no collections there."""
    await world.collection("Tariff orders", "billing")
    admin = create_collection_admin(world.api)
    assert await admin.collections(world.caller("billing", roles=("employee",))) == []
