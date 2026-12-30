"""Knowledge collections for the admin console on real Postgres (AD-KN-01/02/03).

The API login reads and creates under the caller's request context; row-level security is the
authority (I-5). The tests never pre-check a role in Python.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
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
    CollectionSettings,
    InvalidOwnerError,
    NewChunk,
    NewCollection,
    NewIngestionJob,
    UnknownDepartmentError,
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
                "owner_id": str(world.owner_id),
                "department_id": None,
                "personal_data": "mask",
                "effective_from_rule": "document",
                "skip_duplicates": False,
                "extension_count": 0,
                "pattern_count": 0,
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


# ------------------------------------------------------------- the wizard's settings (AD-KN-02)


def _directory(world: World) -> tuple[uuid.UUID, uuid.UUID]:
    """A department, Asha in it as a knowledge owner, Ravi a plain employee. Returns
    (department id, Ravi's id)."""
    with world.root.begin() as conn:
        department = conn.execute(
            text(
                "INSERT INTO identity.department (org_id, code, name) "
                "VALUES (:o, 'COM', 'Commercial') RETURNING id"
            ),
            {"o": world.org_id},
        ).scalar_one()
        conn.execute(
            text("UPDATE identity.app_user SET department_id = :d WHERE id = :u"),
            {"d": department, "u": world.owner_id},
        )
        conn.execute(
            text(
                "INSERT INTO identity.role_assignment (org_id, user_id, role) "
                "VALUES (:o, :u, 'knowledge_owner')"
            ),
            {"o": world.org_id, "u": world.owner_id},
        )
        ravi = conn.execute(
            text("SELECT id FROM identity.app_user WHERE org_id = :o AND id <> :u"),
            {"o": world.org_id, "u": world.owner_id},
        ).scalar_one()
    return department, ravi


SETTINGS = CollectionSettings(
    include_extensions=("docx", "pdf"),
    exclude_patterns=("*draft*", "~$*"),
    max_file_bytes=50 * 1024 * 1024,
    skip_duplicates=True,
    personal_data="hold",
    effective_from_rule="per_file",
)


async def test_the_wizards_settings_are_stored_and_read_back(world: World) -> None:
    department, _ = _directory(world)
    admin = create_collection_admin(world.api)
    owner = world.caller(*OWNER)
    created = await admin.create(
        owner, replace(_new(), department_id=department, settings=SETTINGS)
    )
    assert (created.department_id, created.department_name) == (department, "Commercial")
    detail = await admin.collection(owner, created.id)
    assert detail is not None
    assert detail.settings == SETTINGS
    assert world.scalar(
        "SELECT array_agg(kind) = '{upload}' FROM knowledge.collection_source "
        "WHERE collection_id = :c",
        c=created.id,
    )
    [(topic, payload)] = world.audit(created.id)
    assert topic == "audit.collection_created"
    assert {k: payload[k] for k in ("department_id", "personal_data", "pattern_count")} == {
        "department_id": str(department),
        "personal_data": "hold",
        "pattern_count": 2,
    }
    assert "*draft*" not in str(payload)  # counts, never the owner's patterns


async def test_a_collection_made_without_settings_keeps_the_old_behaviour(world: World) -> None:
    created = await create_collection_admin(world.api).create(world.caller(*OWNER), _new())
    detail = await create_collection_admin(world.api).collection(world.caller(*OWNER), created.id)
    assert detail is not None
    assert detail.settings == CollectionSettings()
    assert created.department_id is None


async def test_the_directory_offers_departments_and_owners_of_this_organisation(
    world: World,
) -> None:
    department, _ = _directory(world)
    admin = create_collection_admin(world.api)
    assert [(d.id, d.name) for d in await admin.departments(world.caller(*OWNER))] == [
        (department, "Commercial")
    ]
    owners = await admin.owners(world.caller(*OWNER))
    assert [(o.id, o.name, o.department) for o in owners] == [
        (world.owner_id, "Asha Rao", "Commercial")
    ]
    other = Caller(uuid.uuid4(), world.owner_id, frozenset(OWNER))
    assert await admin.departments(other) == []
    assert await admin.owners(other) == []


async def test_another_organisations_department_and_a_non_owner_are_refused(world: World) -> None:
    _, ravi = _directory(world)
    with world.root.begin() as conn:
        org = conn.execute(
            text("INSERT INTO identity.org (name, slug) VALUES ('E', :s) RETURNING id"),
            {"s": f"kn-{uuid.uuid4().hex[:12]}"},
        ).scalar_one()
        foreign = conn.execute(
            text(
                "INSERT INTO identity.department (org_id, code, name) "
                "VALUES (:o, 'OPS', 'Operations') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
    admin = create_collection_admin(world.api)
    owner = world.caller(*OWNER)
    with pytest.raises(UnknownDepartmentError):
        await admin.create(owner, replace(_new(), department_id=foreign))
    with pytest.raises(UnknownDepartmentError):
        await admin.create(owner, replace(_new(), department_id=uuid.uuid4()))
    with pytest.raises(InvalidOwnerError):
        await admin.create(owner, replace(_new(), owner_user_id=ravi))
    with world.root.begin() as conn:  # a role that has expired is no role
        conn.execute(
            text(
                "INSERT INTO identity.role_assignment (org_id, user_id, role, granted_at, "
                "expires_at) VALUES (:o, :u, 'knowledge_owner', now() - interval '2 days', "
                "now() - interval '1 day')"
            ),
            {"o": world.org_id, "u": ravi},
        )
    with pytest.raises(InvalidOwnerError):
        await admin.create(owner, replace(_new(), owner_user_id=ravi))
    assert (
        world.scalar("SELECT count(*) FROM knowledge.collection WHERE org_id = :o", o=world.org_id)
        == 0
    )


async def test_another_owner_can_be_named_for_the_collection(world: World) -> None:
    _, ravi = _directory(world)
    with world.root.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO identity.role_assignment (org_id, user_id, role) "
                "VALUES (:o, :u, 'platform_admin')"
            ),
            {"o": world.org_id, "u": ravi},
        )
    created = await create_collection_admin(world.api).create(
        world.caller(*OWNER), replace(_new(), owner_user_id=ravi)
    )
    assert (created.owner_user_id, created.owner_name) == (ravi, "Ravi Das")


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE knowledge.collection SET include_extensions = '{.pdf}' WHERE id = :c",
        "UPDATE knowledge.collection SET exclude_patterns = '{\"a,b\"}' WHERE id = :c",
        "UPDATE knowledge.collection SET exclude_patterns = '{\"\"}' WHERE id = :c",
        "UPDATE knowledge.collection SET max_file_bytes = 0 WHERE id = :c",
        "UPDATE knowledge.collection SET max_file_bytes = 209715201 WHERE id = :c",
        "UPDATE knowledge.collection SET personal_data = 'unmask' WHERE id = :c",
        "UPDATE knowledge.collection SET reading_profile = 'chat' WHERE id = :c",
        "UPDATE knowledge.collection SET effective_from_rule = 'never' WHERE id = :c",
    ],
)
async def test_the_table_refuses_settings_the_api_would_never_write(
    world: World, statement: str
) -> None:
    created = await create_collection_admin(world.api).create(world.caller(*OWNER), _new())
    with pytest.raises(IntegrityError), world.root.begin() as conn:
        conn.execute(text(statement), {"c": created.id})


async def test_intake_reads_the_settings_the_size_the_type_and_duplicates(world: World) -> None:
    admin = create_collection_admin(world.api)
    owner = world.caller(*OWNER)
    collection = (await admin.create(owner, replace(_new(), settings=SETTINGS))).id
    objects = create_object_store(world.api, world.org_id, world.tmp)
    first = await objects.put(b"%PDF-1.7 order", mime="application/pdf", privacy_class="ORG")

    intake = await admin.intake(owner, str(collection), first)
    assert intake is not None
    assert (intake.collection_id, intake.settings) == (collection, SETTINGS)
    assert (intake.size_bytes, intake.media_type, intake.duplicate) == (
        len(b"%PDF-1.7 order"),
        "application/pdf",
        False,
    )
    assert await admin.intake(owner, NAME, first) == intake  # by name, as the route allows

    queued = await create_ingestion_queue(world.api, world.org_id, OWNER).create(
        NewIngestionJob(
            collection_id=collection,
            object_id=first,
            idempotency_key="k-first",
            request_fingerprint=sha("k-first"),
            doc_family_id="order",
            source_ext="pdf",
        )
    )
    # The same bytes again, even stored under another privacy class, are a duplicate.
    again = await objects.put(b"%PDF-1.7 order", mime="application/pdf", privacy_class="RST")
    assert again != first
    for object_id in (first, again):
        found = await admin.intake(owner, str(collection), object_id)
        assert found is not None
        assert found.duplicate

    # A refused copy does not count: the owner may try again.
    worker = create_ingestion_queue(world.worker, world.org_id)
    claimed = await worker.claim("w1")
    assert claimed is not None
    assert claimed.id == queued.id
    assert await worker.quarantine(queued.id, "w1", error_code="corrupt", detail=None)
    found = await admin.intake(owner, str(collection), first)
    assert found is not None
    assert not found.duplicate


async def test_intake_sees_nothing_of_another_organisation(world: World) -> None:
    admin = create_collection_admin(world.api)
    collection = (await admin.create(world.caller(*OWNER), _new())).id
    object_id = await create_object_store(world.api, world.org_id, world.tmp).put(
        b"%PDF-1.7", mime="application/pdf", privacy_class="ORG"
    )
    other = Caller(uuid.uuid4(), world.owner_id, frozenset(OWNER))
    assert await admin.intake(other, str(collection), object_id) is None
    assert await admin.intake(world.caller(*OWNER), str(collection), uuid.uuid4()) is None
    assert await admin.intake(world.caller(*OWNER), str(uuid.uuid4()), object_id) is None
