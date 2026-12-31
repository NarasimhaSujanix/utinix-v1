"""Read Quality on fakes: the worker reports, an owner looks, accepts or has it read again.

The Lens worker runs with Vault's fakes behind the real adapters, as in
`test_api_held_ingestion`, so a scanned page that one reader doubted travels the whole way to
the admin routes and back. `contracts/openapi/admin.yaml` decides the shape of every answer.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock

import httpx
import pytest
import yaml
from fastapi import FastAPI
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from tests.unit import test_api_held_ingestion as held
from utinix.api import read_quality as rq
from utinix.api.app import create_app
from utinix.api.lens_adapters import build_worker_deps
from utinix.cortex.fakes import FakeEmbedder
from utinix.keystone import Principal
from utinix.lens.api import (
    ExtractorRegistry,
    IngestionDeps,
    JobState,
    OcrDeps,
    ingest_object,
)
from utinix.vault.fakes import FakeReadings
from utinix_server import main as server_main

ADMIN = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "admin.yaml"
COLLECTIONS = "/admin/v1/read-quality/collections"
JOBS = "/admin/v1/read-quality/jobs"
SCHEMAS: dict[str, type[BaseModel]] = {
    "ReadQualityCollections": rq.ReadQualityCollections,
    "ReadQualityCollection": rq.ReadQualityCollection,
    "ReadQualityDocuments": rq.ReadQualityDocuments,
    "ReadQualityDocument": rq.ReadQualityDocument,
    "ReadQualityReading": rq.ReadQualityReading,
    "ReadQualityConcern": rq.ReadQualityConcern,
}


class World(held.World):
    """The held tests' organisation, with somewhere to keep readings."""

    def __init__(self, tmp: Path, *, ocr: OcrDeps | None = None) -> None:
        super().__init__(tmp, ocr=ocr)
        self.readings = FakeReadings(self.queue, self.chunks, self.intake)
        self.deps = self.worker(ocr or held.two_readers(agree=True))

    def worker(self, ocr: OcrDeps, name: str = "w1") -> IngestionDeps:
        return build_worker_deps(
            org_id=held.ORG,
            worker=name,
            queue=self.queue,
            intake=self.intake,
            chunks=self.chunks,
            objects=self.objects,
            embedder=FakeEmbedder(dim=1024),
            manifest=self.manifest,
            registry=ExtractorRegistry((held.ScannedTariff(),)),
            ocr=ocr,
            held=self.chunks,
            readings=getattr(self, "readings", None),
        )

    def api(self, *roles: str, user: uuid.UUID = held.OWNER, org: uuid.UUID = held.ORG) -> FastAPI:
        app = create_app(readings=self.readings)
        app.state.dev_principal = _who(*roles, user=user, org=org)
        return app


def _who(*roles: str, user: uuid.UUID = held.OWNER, org: uuid.UUID = held.ORG) -> Principal:
    return Principal(user_id=str(user), org_id=org, groups=frozenset(), roles=frozenset(roles))


async def _call(app: FastAPI, method: str, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


async def _get(app: FastAPI, path: str) -> dict[str, Any]:
    response = await _call(app, "GET", path)
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json())


def _spec() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))


def _errors(schema_name: str, body: object) -> list[str]:
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": _spec()["components"]}
    validator: Any = Draft202012Validator(schema)  # jsonschema's stubs leave iter_errors untyped
    return [error.message for error in validator.iter_errors(body)]


def _problem(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


# ---------------------------------------------------------------------------- the contract


@pytest.mark.parametrize("name", list(SCHEMAS))
def test_every_model_matches_the_contract_schema(name: str) -> None:
    declared = _spec()["components"]["schemas"][name]
    fields = SCHEMAS[name].model_fields
    assert set(declared["properties"]) == set(fields)
    assert set(declared["required"]) == {n for n, f in fields.items() if f.is_required()}


def test_the_router_serves_exactly_the_contract_operations() -> None:
    routes = {
        (r.path, method.lower(), r.operation_id)
        for r in rq.build_router(None).routes
        if isinstance(r, APIRoute)
        for method in r.methods or ()
    }
    declared = {
        (path, method, operation["operationId"])
        for path, operations in _spec()["paths"].items()
        if path.startswith("/admin/v1/read-quality")
        for method, operation in operations.items()
    }
    assert routes == declared
    assert len(routes) == 4


# ------------------------------------------------------------------------------- reading


async def test_a_file_read_without_doubt_shows_100(world: World) -> None:
    job = await world.ingest()
    assert job.state is JobState.SUCCEEDED
    app = world.api("knowledge_owner")

    collections = await _get(app, COLLECTIONS)
    assert _errors("ReadQualityCollections", collections) == []
    assert collections == {
        "items": [
            {
                "collection_id": str(held.TARIFFS.id),
                "name": "Tariffs",
                "documents": 1,
                "quality": 100,
                "parts": 3,
                "clean": 3,
                "tables": 1,
                "tables_clean": 1,
                "to_check": 0,
            }
        ]
    }
    documents = await _get(app, f"{COLLECTIONS}/{held.TARIFFS.id}")
    assert _errors("ReadQualityDocuments", documents) == []
    (document,) = documents["items"]
    assert (document["in_force"], document["version_no"]) == (True, 1)
    assert document["job"]["job_id"] == job.job_id
    reading = document["reading"]
    assert (reading["quality"], reading["concerns"]) == (100, [])
    assert "accepted_at" not in reading


async def test_a_doubtful_table_lowers_it_and_names_the_page_not_the_numbers(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    world = World(tmp_path, ocr=held.two_readers())
    await world.ingest()
    path = f"{COLLECTIONS}/{held.TARIFFS.id}"
    response = await _call(world.api("auditor"), "GET", path)
    (document,) = response.json()["items"]
    assert _errors("ReadQualityDocuments", response.json()) == []
    assert document["job"]["state"] == "held"
    assert (document["in_force"], "version_no" in document) == (False, False)
    assert document["reading"]["quality"] == 66, "rounded down: 2 of 3 pages"
    assert document["reading"]["concerns"] == [{"page": 3, "problem": "table_numbers"}]
    for word in ("3.70", "3.10", "licensee"):
        assert word not in response.text
        assert word not in caplog.text


async def test_the_newest_files_masked_name_tells_two_untitled_scans_apart(world: World) -> None:
    job = await world.ingest()
    path = f"{COLLECTIONS}/{held.TARIFFS.id}"
    (document,) = (await _get(world.api("knowledge_owner"), path))["items"]
    assert "file_name" not in document, "a file stored without a name has none to show"
    world.readings.names[world.row(job).object_id] = "site visit [PHONE].jpg"
    body = await _get(world.api("knowledge_owner"), path)
    assert body["items"][0]["file_name"] == "site visit [PHONE].jpg"
    assert _errors("ReadQualityDocuments", body) == []


async def test_the_reading_in_force_names_its_own_job_when_a_newer_file_waits(world: World) -> None:
    # The page accepts the reading by this id: the newest job's would accept the wrong file.
    published = await world.ingest()
    world.deps = world.worker(held.two_readers())
    newer = await world.ingest(held.PDF + b"\n% next edition")
    assert newer.state is JobState.HELD
    body = await _get(world.api("knowledge_owner"), f"{COLLECTIONS}/{held.TARIFFS.id}")
    (document,) = body["items"]
    assert document["job"]["job_id"] == newer.job_id
    assert document["reading"]["job_id"] == published.job_id
    assert document["reading"]["quality"] == 100


async def test_an_empty_collection_has_no_quality_rather_than_zero(world: World) -> None:
    body = await _get(world.api("knowledge_owner"), COLLECTIONS)
    assert body["items"][0]["documents"] == 0
    assert "quality" not in body["items"][0]
    assert _errors("ReadQualityCollections", body) == []


async def test_who_may_look(world: World) -> None:
    await world.ingest()
    for role in ("knowledge_owner", "platform_admin", "auditor"):
        assert (await _get(world.api(role), COLLECTIONS))["items"], role
    path = f"{COLLECTIONS}/{held.TARIFFS.id}"
    for where in (COLLECTIONS, path):
        _problem(await _call(world.api("employee"), "GET", where), 403, "forbidden")
    stranger = world.api("knowledge_owner", org=uuid.uuid4())
    assert await _get(stranger, COLLECTIONS) == {"items": []}
    _problem(await _call(stranger, "GET", path), 404, "collection_not_found")
    for missing in (str(uuid.uuid4()), "Tariffs"):
        response = await _call(world.api("auditor"), "GET", f"{COLLECTIONS}/{missing}")
        _problem(response, 404, "collection_not_found")


# ----------------------------------------------------------------------------- answering


async def test_an_owner_accepts_a_reading(tmp_path: Path) -> None:
    world = World(tmp_path, ocr=held.two_readers())
    job = await world.ingest()
    app = world.api("knowledge_owner")
    assert (await _get(app, COLLECTIONS))["items"][0]["to_check"] == 1
    for _ in range(2):  # accepting again changes nothing
        response = await _call(app, "POST", f"{JOBS}/{job.job_id}/accept")
        assert (response.status_code, response.content) == (204, b"")
    assert (await _get(app, COLLECTIONS))["items"][0]["to_check"] == 0
    (document,) = (await _get(app, f"{COLLECTIONS}/{held.TARIFFS.id}"))["items"]
    assert document["reading"]["accepted_at"]
    assert document["reading"]["quality"] == 66, "looked at, not read better"
    payload = {"job_id": job.job_id, "actor_id": str(held.OWNER)}
    assert world.readings.outbox == [("audit.reading_accepted", payload)]


async def test_a_worker_that_lost_the_job_does_not_take_the_acceptance_back(world: World) -> None:
    """Review of #738: w1's lease ran out while it read the file. w2 took the job over and
    finished it, and the owner accepted that reading. Then w1 gets to the end of its own run."""
    late = world.deps
    world.deps = world.worker(held.two_readers(agree=True), "w2")
    job = await world.ingest()
    app, path = world.api("knowledge_owner"), f"{COLLECTIONS}/{held.TARIFFS.id}"
    assert (await _call(app, "POST", f"{JOBS}/{job.job_id}/accept")).status_code == 204
    (accepted,) = (await _get(app, path))["items"]
    assert accepted["reading"]["accepted_at"]

    claimed = replace(job, state=JobState.RUNNING)  # as w1 has held it since its claim
    result = await ingest_object(late, claimed)

    (document,) = (await _get(app, path))["items"]
    assert document["reading"].get("accepted_at") == accepted["reading"]["accepted_at"]
    assert (document, result) == (accepted, claimed)


async def test_a_reread_takes_the_old_passages_place_only_when_it_worked(world: World) -> None:
    job = await world.ingest()
    before = await world.search()
    app = world.api("platform_admin")
    response = await _call(app, "POST", f"{JOBS}/{job.job_id}/reread")
    assert response.status_code == 202, response.text
    assert _errors("IngestionAccepted", response.json()) == []
    new = response.json()["job_id"]
    assert new != job.job_id
    _problem(await _call(app, "POST", f"{JOBS}/{new}/reread"), 409, "document_busy")
    assert await world.search() == before, "searched as it was while it is read again"

    done = await held.run_pending_job(world.worker(held.two_readers(agree=True)))
    assert done is not None
    assert (done.job_id, done.state) == (new, JobState.SUCCEEDED)
    assert await world.search() == before
    (document,) = (await _get(app, f"{COLLECTIONS}/{held.TARIFFS.id}"))["items"]
    assert (document["job"]["job_id"], document["version_no"]) == (new, 1)
    assert document["reading"]["job_id"] == new


async def test_a_file_whose_version_has_ended_is_not_read_again(world: World) -> None:
    job = await world.ingest()
    version = world.row(job).document_version_id
    assert version is not None
    world.retrieval.chunks = [
        held.replace(c, valid_to=c.valid_from) if c.document_version_id == version else c
        for c in world.retrieval.chunks
    ]
    response = await _call(world.api("knowledge_owner"), "POST", f"{JOBS}/{job.job_id}/reread")
    _problem(response, 409, "version_ended")


@pytest.mark.parametrize("answer", ["accept", "reread"])
async def test_only_an_owner_or_admin_answers(world: World, answer: str) -> None:
    job = await world.ingest()
    path = f"{JOBS}/{job.job_id}/{answer}"
    for role in ("auditor", "employee"):
        _problem(await _call(world.api(role), "POST", path), 403, "forbidden")
    stranger = world.api("knowledge_owner", org=uuid.uuid4())
    _problem(await _call(stranger, "POST", path), 404, "job_not_found")
    for unknown in (str(uuid.uuid4()), "not-an-id"):
        response = await _call(world.api("knowledge_owner"), "POST", f"{JOBS}/{unknown}/{answer}")
        _problem(response, 404, "job_not_found")
    assert world.readings.outbox == []


# ------------------------------------------------------------------------ when it cannot


ROUTES = [
    ("GET", COLLECTIONS),
    ("GET", f"{COLLECTIONS}/{uuid.uuid4()}"),
    ("POST", f"{JOBS}/{uuid.uuid4()}/accept"),
    ("POST", f"{JOBS}/{uuid.uuid4()}/reread"),
]


def broken(error: Exception) -> Any:
    """Vault as it is when it fails: every call raises the same error."""
    vault = AsyncMock()
    for name in ("collections", "documents", "accept", "reread"):
        getattr(vault, name).side_effect = error
    return vault


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_no_store_or_no_database_is_a_503(method: str, path: str) -> None:
    for store in (None, broken(ConnectionError("db:5432 refused"))):
        app = create_app(readings=store)
        app.state.dev_principal = _who("knowledge_owner")
        response = await _call(app, method, path)
        _problem(response, 503, "read_quality_unavailable")
        assert "5432" not in response.text


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_the_routes_are_never_open(world: World, method: str, path: str) -> None:
    app = create_app(readings=world.readings)
    app.state.dev_principal = None
    response = await _call(app, method, path)
    assert response.status_code in {401, 503}
    assert response.json()["code"] != "read_quality_unavailable"


async def test_a_role_the_database_refuses_is_a_403() -> None:
    app = create_app(readings=broken(PermissionError("stale session")))
    app.state.dev_principal = _who("knowledge_owner")
    for method, path in ROUTES[2:]:
        _problem(await _call(app, method, path), 403, "forbidden")


def test_the_server_reads_from_vault_only_when_there_is_a_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert server_main.readings_from_env({}) is None
    made: list[str] = []

    def engine(url: str) -> object:
        made.append(url)
        return object()

    monkeypatch.setattr(server_main.vault, "create_engine", engine)
    assert server_main.readings_from_env({"UTINIX_DATABASE_URL": "postgresql://x"}) is not None
    assert made == ["postgresql://x"]
