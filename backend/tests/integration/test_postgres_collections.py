"""Knowledge collections for the admin console on real Postgres (AD-KN-01/02/03).

The API login reads and creates under the caller's request context; row-level security is the
authority (I-5). The tests never pre-check a role in Python.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault.api import (
    create_chunk_repository,
    create_collection_admin,
    create_ingestion_queue,
    create_knowledge_intake,
    create_object_store,
)
from utinix.vault.ports import (
    Caller,
    CollectionNameTakenError,
    NewChunk,
    NewCollection,
    NewIngestionJob,
    UnknownGroupsError,
)

pytestmark = pytest.mark.integration

OWNER = ("knowledge_owner",)
DENSE = [1.0] + [0.0] * 1023
NAME = "Tariff orders"


def sha(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


@dataclass(frozen=True)
class World:
    """One organisation with two groups, an owner and a member, seen through both logins."""

    api: AsyncEngine
    worker: AsyncEngine
    root: Engine
    org_id: uuid.UUID
    owner_id: uuid.UUID
    tmp: Path

    def caller(self, *roles: str, user: uuid.UUID | None = None) -> Caller:
        return Caller(self.org_id, user or self.owner_id, frozenset(roles))

    def scalar(self, statement: str, **params: object) -> object:
        with self.root.begin() as conn:
            return conn.execute(text(statement), params).scalar_one()

    def audit(self, collection_id: uuid.UUID) -> list[tuple[str, dict[str, object]]]:
        with self.root.begin() as conn:
            rows = conn.execute(
                text(
                    "SELECT topic, payload FROM ops.outbox "
                    "WHERE payload->>'collection_id' = :c ORDER BY created_at"
                ),
                {"c": str(collection_id)},
            )
            return [(row.topic, dict(row.payload)) for row in rows]

    async def job(self, collection_id: uuid.UUID, key: str, name: str) -> uuid.UUID:
        object_id = await create_object_store(self.api, self.org_id, self.tmp).put(
            key.encode(), mime="application/pdf", privacy_class="ORG", display_name=MaskedText(name)
        )
        job = await create_ingestion_queue(self.api, self.org_id, OWNER).create(
            NewIngestionJob(
                collection_id=collection_id,
                object_id=object_id,
                idempotency_key=key,
                request_fingerprint=sha(key),
                doc_family_id=key,
                source_ext="pdf",
            )
        )
        return job.id


@pytest.fixture
def world(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, migrated_engine: Engine, tmp_path: Path
) -> World:
    with migrated_engine.begin() as conn:
        org_id = conn.execute(
            text("INSERT INTO identity.org (name, slug) VALUES ('D', :s) RETURNING id"),
            {"s": f"kn-{uuid.uuid4().hex[:12]}"},
        ).scalar_one()
        users = [
            conn.execute(
                text(
                    "INSERT INTO identity.app_user (org_id, idp_subject, display_name) "
                    "VALUES (:o, :s, :n) RETURNING id"
                ),
                {"o": org_id, "s": f"sub-{name}", "n": name},
            ).scalar_one()
            for name in ("Asha Rao", "Ravi Das")
        ]
        for group, members in (("billing", users), ("all-staff", users[:1])):
            group_id = conn.execute(
                text(
                    "INSERT INTO identity.user_group (org_id, name, source) "
                    "VALUES (:o, :n, 'local') RETURNING id"
                ),
                {"o": org_id, "n": group},
            ).scalar_one()
            for user in members:
                conn.execute(
                    text(
                        "INSERT INTO identity.group_member (org_id, group_id, user_id, source) "
                        "VALUES (:o, :g, :u, 'local')"
                    ),
                    {"o": org_id, "g": group_id, "u": user},
                )
    return World(api_engine, worker_engine, migrated_engine, org_id, users[0], tmp_path)


def _new(name: str = NAME, *groups: str) -> NewCollection:
    return NewCollection(
        name=name,
        privacy_class="RST",
        audience=groups or ("billing",),
        description="Orders and amendments",
    )


@pytest.mark.parametrize("role", ["knowledge_owner", "platform_admin"])
async def test_a_writer_creates_a_collection_and_reads_it_back(world: World, role: str) -> None:
    admin = create_collection_admin(world.api)
    created = await admin.create(world.caller(role), _new(NAME, "billing", "all-staff"))

    assert (created.name, created.privacy_class, created.owner_user_id) == (
        NAME,
        "RST",
        world.owner_id,
    )
    assert (created.owner_name, created.documents, created.reading) == ("Asha Rao", 0, False)
    assert world.scalar(
        "SELECT status = 'active' AND default_audience = '{billing,all-staff}' "
        "FROM knowledge.collection WHERE id = :c",
        c=created.id,
    )
    assert [c.id for c in await admin.collections(world.caller(role))] == [created.id]
    detail = await admin.collection(world.caller("auditor"), created.id)
    assert detail is not None
    assert (detail.description, detail.audience, detail.documents) == (
        "Orders and amendments",
        ("billing", "all-staff"),
        (),
    )
    assert world.audit(created.id) == [
        (
            "audit.collection_created",
            {
                "collection_id": str(created.id),
                "privacy_class": "RST",
                "group_count": 2,
                "actor_id": str(world.owner_id),
            },
        )
    ]


@pytest.mark.parametrize("roles", [("auditor",), ("employee",), ()])
async def test_a_caller_without_a_writers_role_cannot_insert(
    world: World, roles: tuple[str, ...]
) -> None:
    admin = create_collection_admin(world.api)
    with pytest.raises(PermissionError):
        await admin.create(world.caller(*roles), _new())
    assert (
        world.scalar("SELECT count(*) FROM knowledge.collection WHERE org_id = :o", o=world.org_id)
        == 0
    )
    assert (
        world.scalar(
            "SELECT count(*) FROM ops.outbox "
            "WHERE org_id = :o AND topic = 'audit.collection_created'",
            o=world.org_id,
        )
        == 0
    )


async def test_a_name_is_unique_in_any_case(world: World) -> None:
    admin = create_collection_admin(world.api)
    await admin.create(world.caller(*OWNER), _new(NAME))
    with pytest.raises(CollectionNameTakenError):
        await admin.create(world.caller("platform_admin"), _new(NAME.upper()))
    assert (
        world.scalar("SELECT count(*) FROM knowledge.collection WHERE org_id = :o", o=world.org_id)
        == 1
    )


async def test_a_group_the_organisation_does_not_have_is_refused(world: World) -> None:
    admin = create_collection_admin(world.api)
    with pytest.raises(UnknownGroupsError) as refused:
        await admin.create(world.caller(*OWNER), _new(NAME, "billing", "board", "hr"))
    assert refused.value.missing == 2
    assert "board" not in str(refused.value)
    assert (
        world.scalar("SELECT count(*) FROM knowledge.collection WHERE org_id = :o", o=world.org_id)
        == 0
    )


async def test_only_readers_of_the_organisation_see_a_collection(world: World) -> None:
    admin = create_collection_admin(world.api)
    created = await admin.create(world.caller(*OWNER), _new())
    for nobody in (
        world.caller("employee"),
        world.caller(),
        Caller(uuid.uuid4(), world.owner_id, frozenset(OWNER)),  # another organisation
    ):
        assert await admin.collections(nobody) == []
        assert await admin.collection(nobody, created.id) is None
    assert await admin.collection(world.caller(*OWNER), uuid.uuid4()) is None


async def test_the_wizard_lists_the_organisations_groups_with_members(world: World) -> None:
    groups = await create_collection_admin(world.api).groups(world.caller(*OWNER))
    assert [(g.name, g.members) for g in groups] == [("all-staff", 1), ("billing", 2)]
    other = Caller(uuid.uuid4(), world.owner_id, frozenset(OWNER))
    assert await create_collection_admin(world.api).groups(other) == []


async def test_the_list_and_detail_show_documents_and_job_states(world: World) -> None:
    admin = create_collection_admin(world.api)
    owner = world.caller(*OWNER)
    collection = (await admin.create(owner, _new())).id

    # A published document, in force since yesterday.
    document = await create_knowledge_intake(world.worker, world.org_id).family_document(
        collection, "tariff", "Tariff order 2026"
    )
    await create_chunk_repository(world.worker).publish_version(
        world.org_id,
        document,
        [NewChunk("tariff 2026", DENSE, frozenset({"billing"}), clause_key="1")],
        datetime.now(UTC) - timedelta(days=1),
        sha256=sha("tariff 2026"),
    )
    # A job the worker quarantined, then one still waiting in the queue.
    refused = await world.job(collection, "k-refused", "scan-a.pdf")
    worker = create_ingestion_queue(world.worker, world.org_id)
    claimed = await worker.claim("w1")
    assert claimed is not None
    assert claimed.id == refused
    assert await worker.quarantine(refused, "w1", error_code="corrupt", detail=None)
    waiting = await world.job(collection, "k-waiting", "scan-b.pdf")

    [summary] = await admin.collections(owner)
    assert (summary.id, summary.documents, summary.reading) == (collection, 1, True)
    waiting_at = world.scalar(
        "SELECT created_at FROM knowledge.ingestion_job WHERE id = :j", j=waiting
    )
    assert summary.last_activity == waiting_at

    detail = await admin.collection(world.caller("auditor"), collection)
    assert detail is not None
    rows = [(d.name, d.state, d.source_ext, d.version_no, d.failure_code) for d in detail.documents]
    assert rows == [
        ("scan-b.pdf", "processing", "pdf", None, None),
        ("scan-a.pdf", "quarantined", "pdf", None, "corrupt"),
        ("Tariff order 2026", "live", None, 1, None),
    ]
    published = detail.documents[2]
    assert published.effective_from is not None
    assert published.page_count is None

    # Once the waiting job is done, nothing is reading.
    assert await worker.claim("w1") is not None
    assert await worker.complete(waiting, "w1", chunk_count=0, document_id=None, version_id=None)
    [after] = await admin.collections(owner)
    assert not after.reading
