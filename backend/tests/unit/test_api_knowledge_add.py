"""POST /api/v1/knowledge/{id}/docs: a knowledge owner adds a file from the Employee app (#167).

The file goes the console's way: the same checks, store and queue. What happens to it then is
the Lens worker's, tested there; here, who may add, what is refused, and what the owner sees.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock

import httpx
import pytest
import yaml
from fastapi import FastAPI
from jsonschema import Draft202012Validator

from utinix.api.app import create_app
from utinix.api.lens_adapters import VaultJobStore
from utinix.keystone import Principal
from utinix.vault.fakes import (
    FakeChunkRepository,
    FakeIngestionQueue,
    FakeKnowledgeIntake,
    FakeKnowledgeReader,
    FakeObjectStore,
    FakeReadings,
    FakeRetrieval,
)
from utinix.vault.ports import CollectionRef, IngestionJobRow, ReadableDocument, Upload

CHAT = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "chat.yaml"
ORG = uuid.uuid4()
TARIFFS, LEGAL = uuid.uuid4(), uuid.uuid4()
NOTE = b"Tariff schedule for domestic consumers of the licensee, effective this year."
LIVE = ReadableDocument(uuid.uuid4(), "order.pdf", "pdf", 1, datetime(2026, 1, 1, tzinfo=UTC))
DOCS = f"/api/v1/knowledge/{TARIFFS}/docs"


class _Objects(FakeObjectStore):
    """A store whose objects the job queue can see, as both do in one database."""

    def __init__(self, intake: FakeKnowledgeIntake) -> None:
        super().__init__()
        self._intake = intake

    async def put(self, data: Upload, **kwargs: Any) -> uuid.UUID:
        object_id = await super().put(data, **kwargs)
        self._intake.objects.add(object_id)
        return object_id


class World:
    def __init__(self) -> None:
        self.reader = FakeKnowledgeReader(ORG)
        self.reader.add(TARIFFS, "Tariffs", {"field-staff"}, [LIVE])
        self.reader.add(LEGAL, "Legal", {"legal"}, [])
        chunks = FakeChunkRepository(FakeRetrieval())
        self.intake = FakeKnowledgeIntake(chunks, ORG)
        self.intake.collections[TARIFFS] = CollectionRef(
            TARIFFS, "Tariffs", "ORG", frozenset({"field-staff"})
        )
        self.queue = FakeIngestionQueue()
        self.objects = _Objects(self.intake)
        self.readings = FakeReadings(self.queue, chunks, self.intake)

    def app(self, *roles: str, **missing: None) -> FastAPI:
        parts: dict[str, Any] = {
            "knowledge": self.reader,
            "readings": self.readings,
            "stores_for": self.store,
            "jobs_for": self.jobs,
        }
        app = create_app(**(parts | missing))
        app.state.dev_principal = Principal(
            user_id="asha", org_id=ORG, groups=frozenset({"field-staff"}), roles=frozenset(roles)
        )
        return app

    def store(self, _who: Principal) -> FakeObjectStore:
        return self.objects

    def jobs(self, _who: Principal) -> VaultJobStore:
        return VaultJobStore(self.queue, self.intake)

    def set_job(self, **changes: Any) -> IngestionJobRow:
        (job,) = self.queue.jobs.values()
        self.queue.jobs[job.id] = replace(job, **changes)
        return self.queue.jobs[job.id]


async def call(app: FastAPI, method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def form(data: bytes = NOTE, name: str = "tariff.txt") -> dict[str, Any]:
    return {"files": {"file": (name, data, "application/octet-stream")}}


async def docs(world: World, *roles: str) -> list[dict[str, Any]]:
    answer = await call(world.app(*roles), "GET", f"/api/v1/knowledge/{TARIFFS}")
    assert answer.status_code == 200
    return cast("list[dict[str, Any]]", answer.json()["docs"])


@pytest.mark.parametrize("role", ["knowledge_owner", "platform_admin"])
async def test_an_owners_file_is_stored_and_queued_for_lens(role: str) -> None:
    world = World()
    answer = await call(world.app(role), "POST", DOCS, **form())
    assert answer.status_code == 202, answer.text
    (job,) = world.queue.jobs.values()
    assert answer.json() == {
        "id": str(job.id), "name": "tariff.txt", "type": "TXT", "status": "processing",
    }  # fmt: skip
    spec = yaml.safe_load(CHAT.read_text(encoding="utf-8"))
    schema = {"$ref": "#/components/schemas/KnowledgeDoc", "components": spec["components"]}
    cast("Any", Draft202012Validator)(schema).validate(answer.json())
    assert (job.collection_id, job.source_ext, job.status) == (TARIFFS, "txt", "queued")
    assert world.objects.objects[job.object_id] == NOTE
    assert world.objects.status[job.object_id] == "pending"  # not readable before the scan


@pytest.mark.parametrize("roles", [(), ("employee",), ("auditor",)])
async def test_others_may_not_add_and_nothing_is_kept(roles: tuple[str, ...]) -> None:
    world = World()
    answer = await call(world.app(*roles), "POST", DOCS, **form())
    assert (answer.status_code, answer.json()["code"]) == (403, "forbidden")
    assert (world.objects.objects, world.queue.jobs) == ({}, {})


async def test_nobody_signed_in_is_401() -> None:
    app = World().app("knowledge_owner")
    app.state.dev_principal = None
    assert (await call(app, "POST", DOCS, **form())).status_code == 401


@pytest.mark.parametrize("wanted", [str(LEGAL), str(uuid.uuid4()), "not-an-id"])
async def test_a_collection_the_owner_cannot_open_is_404_and_nothing_is_kept(wanted: str) -> None:
    world = World()
    path = f"/api/v1/knowledge/{wanted}/docs"
    answer = await call(world.app("knowledge_owner"), "POST", path, **form())
    assert (answer.status_code, answer.json()["code"]) == (404, "collection_not_found")
    assert world.objects.objects == {}


async def test_a_file_lens_would_refuse_is_refused_with_its_reason() -> None:
    world = World()
    answer = await call(world.app("knowledge_owner"), "POST", DOCS, **form(b"MZ\x90\x00", "a.exe"))
    assert answer.status_code in {415, 422}
    assert world.objects.objects == {}


async def test_what_is_missing_answers_503() -> None:
    owner = "knowledge_owner"
    for name in ("knowledge", "stores_for", "jobs_for"):
        answer = await call(World().app(owner, **{name: None}), "POST", DOCS, **form())
        assert answer.status_code == 503, name
    world = World()
    world.objects.put = AsyncMock(side_effect=ConnectionError)
    answer = await call(world.app(owner), "POST", DOCS, **form())
    assert (answer.status_code, answer.json()["code"]) == (503, "storage_unavailable")


async def test_an_owner_sees_the_file_while_it_is_read() -> None:
    world = World()
    await call(world.app("knowledge_owner"), "POST", DOCS, **form())
    waiting, live = await docs(world, "knowledge_owner")
    assert (waiting["status"], waiting["type"], live["name"]) == ("processing", "TXT", "order.pdf")
    # A job that waits for its virus scan is stored as a failure to try again: still under way.
    world.set_job(error_code="dependency_unavailable", failure_detail="scan_pending",
                  failure_retryable=True)  # fmt: skip
    assert (await docs(world, "knowledge_owner"))[0]["status"] == "processing"


@pytest.mark.parametrize(
    ("status", "code", "shown"),
    [("quarantined", "encrypted", "rejected"), ("held", "low_quality", "held")],
)
async def test_an_owner_sees_why_a_file_is_not_searchable(
    status: str, code: str, shown: str
) -> None:
    world = World()
    await call(world.app("knowledge_owner"), "POST", DOCS, **form())
    job = world.set_job(status=status, error_code=code, failure_retryable=False)
    world.readings.names[job.object_id] = "tariff.txt"
    first = (await docs(world, "knowledge_owner"))[0]
    assert first == {
        "id": str(job.id), "name": "tariff.txt", "type": "TXT", "status": shown, "reason": code,
    }  # fmt: skip


async def test_a_published_file_is_listed_once_and_others_see_no_job() -> None:
    world = World()
    await call(world.app("knowledge_owner"), "POST", DOCS, **form())
    for roles in ((), ("auditor",)):
        assert [d["name"] for d in await docs(world, *roles)] == ["order.pdf"]
    world.set_job(status="done")
    assert [d["name"] for d in await docs(world, "knowledge_owner")] == ["order.pdf"]


async def test_logs_name_no_file_or_person(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    await call(World().app("knowledge_owner"), "POST", DOCS, **form(name="Ramesh salary.txt"))
    written = caplog.text + "".join(str(r.__dict__) for r in caplog.records)
    for private in ("Ramesh", "salary", "Tariffs", "asha"):
        assert private not in written


async def test_a_refused_new_version_is_shown_beside_the_one_in_force() -> None:
    world = World()
    await call(world.app("knowledge_owner"), "POST", DOCS, **form(name="order.pdf.txt"))
    world.set_job(status="quarantined", error_code="encrypted", failure_retryable=False)
    listed = await docs(world, "knowledge_owner")
    assert [(d["status"], d.get("reason")) for d in listed] == [
        ("rejected", "encrypted"),
        ("live", None),
    ]
