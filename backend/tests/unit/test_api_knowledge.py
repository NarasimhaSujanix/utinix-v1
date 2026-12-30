"""/api/v1/knowledge on fakes: what an employee sees of their collections (#167).

`contracts/openapi/chat.yaml` decides the shape. Who may see what is SQL's, and is tested on
Postgres in `test_postgres_knowledge_reader`; here, that the session's groups are what is asked.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock

import httpx
import pytest
import yaml
from fastapi import FastAPI
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator

from utinix.api import knowledge
from utinix.api.app import create_app
from utinix.api.knowledge_uploads import KnowledgeFiles
from utinix.keystone import Principal
from utinix.vault.fakes import FakeKnowledgeReader
from utinix.vault.ports import ReadableDocument, Reading, ReadingConcern
from utinix_server import main as server_main

CHAT = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "chat.yaml"
ORG = uuid.uuid4()
TARIFFS, LEGAL = uuid.uuid4(), uuid.uuid4()
JAN = datetime(2026, 1, 1, tzinfo=UTC)
POOR = Reading(
    "scanned", 3, 3, 2, tables=2, tables_clean=1, scripts=("latin",),
    concerns=(ReadingConcern(2, "unsure"), ReadingConcern(None, "picture_not_read")),
)  # fmt: skip
SCAN = ReadableDocument(uuid.uuid4(), "order [PHONE].pdf", "pdf", 2, JAN, POOR, accepted=True)
OLD = ReadableDocument(uuid.uuid4(), "Circular 12", None, 1, None)


def store() -> FakeKnowledgeReader:
    reader = FakeKnowledgeReader(ORG)
    reader.add(TARIFFS, "Tariffs", {"field-staff"}, [SCAN, OLD])
    reader.add(LEGAL, "Legal", {"legal"}, [])
    return reader


def app_for(
    reader: FakeKnowledgeReader | None, *groups: str, roles: tuple[str, ...] = ()
) -> FastAPI:
    app = create_app(knowledge=reader)
    app.state.dev_principal = Principal(
        user_id="asha", org_id=ORG, groups=frozenset(groups), roles=frozenset(roles)
    )
    return app


async def get(app: FastAPI, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


def valid(name: str, body: object) -> None:
    spec = yaml.safe_load(CHAT.read_text(encoding="utf-8"))
    schema = {"$ref": f"#/components/schemas/{name}", "components": spec["components"]}
    cast("Any", Draft202012Validator)(schema).validate(body)


async def test_the_list_has_the_callers_collections_and_their_read_quality() -> None:
    answer = await get(app_for(store(), "field-staff"), "/api/v1/knowledge")
    assert answer.status_code == 200
    (tariffs,) = answer.json()
    valid("KnowledgeCollection", tariffs)
    assert tariffs == {
        "id": str(TARIFFS), "name": "Tariffs", "role": "reader", "count": 2, "quality": [66, 50],
    }  # fmt: skip


async def test_a_collection_comes_with_its_files() -> None:
    answer = await get(app_for(store(), "field-staff"), f"/api/v1/knowledge/{TARIFFS}")
    assert answer.status_code == 200
    valid("KnowledgeCollection", answer.json())
    by_name = {doc["name"]: doc for doc in answer.json()["docs"]}
    assert by_name["order [PHONE].pdf"] == {
        "id": str(SCAN.id), "name": "order [PHONE].pdf", "type": "PDF", "status": "live",
        "effectiveAt": "2026-01-01T00:00:00Z", "version": 2, "quality": 66, "pages": 3,
        "concerns": [{"page": 2, "problem": "unsure"}, {"problem": "picture_not_read"}],
        "checked": True,
    }  # fmt: skip
    # No reading is not a bad reading: no figure at all, never 0.
    assert by_name["Circular 12"] == {
        "id": str(OLD.id), "name": "Circular 12", "status": "live", "version": 1,
    }  # fmt: skip


async def test_a_collection_without_readings_or_tables_makes_up_no_figure() -> None:
    reader = store()
    typed = ReadableDocument(uuid.uuid4(), "typed.pdf", "pdf", 1, JAN, Reading("typed", 1, 1, 1))
    reader.add(uuid.uuid4(), "Typed", {"typed"}, [typed])
    (empty,) = (await get(app_for(reader, "legal"), "/api/v1/knowledge")).json()
    assert (empty["count"], "quality" in empty) == (0, False)
    (no_tables,) = (await get(app_for(reader, "typed"), "/api/v1/knowledge")).json()
    assert no_tables["quality"] == [100]


async def test_an_owner_is_named_one() -> None:
    app = app_for(store(), "field-staff", roles=("knowledge_owner",))
    (tariffs,) = (await get(app, "/api/v1/knowledge")).json()
    assert tariffs["role"] == "owner"


@pytest.mark.parametrize("wanted", [str(LEGAL), str(uuid.uuid4()), "not-an-id"])
async def test_someone_elses_collection_and_no_collection_look_the_same(wanted: str) -> None:
    answer = await get(app_for(store(), "field-staff"), f"/api/v1/knowledge/{wanted}")
    assert (answer.status_code, answer.json()["code"]) == (404, "collection_not_found")
    assert wanted not in answer.text


async def test_nobody_signed_in_is_401_and_the_query_names_no_one() -> None:
    app = create_app(knowledge=store())
    for path in ("/api/v1/knowledge", f"/api/v1/knowledge/{TARIFFS}"):
        assert (await get(app, path)).status_code == 401
    asked = await get(app_for(store()), "/api/v1/knowledge?groups=field-staff&role=owner")
    assert asked.json() == []


async def test_no_database_or_a_lost_one_is_503() -> None:
    lost = store()
    lost.collections = AsyncMock(side_effect=ConnectionError)
    lost.collection = AsyncMock(side_effect=ConnectionError)
    for reader in (None, lost):
        for path in ("/api/v1/knowledge", f"/api/v1/knowledge/{TARIFFS}"):
            answer = await get(app_for(reader, "field-staff"), path)
            assert (answer.status_code, answer.json()["code"]) == (503, "knowledge_unavailable")


async def test_logs_name_no_file_or_collection(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    await get(app_for(store(), "field-staff"), f"/api/v1/knowledge/{TARIFFS}")
    written = caplog.text + "".join(str(r.__dict__) for r in caplog.records)
    for private in ("Tariffs", "order", "Circular", "field-staff", "asha"):
        assert private not in written


def test_the_router_serves_contract_operations() -> None:
    spec = yaml.safe_load(CHAT.read_text(encoding="utf-8"))
    served = {
        (method.lower(), route.path.replace("{collection_id}", "{id}"), route.operation_id)
        for route in knowledge.build_router(None, KnowledgeFiles(None)).routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }
    assert served == {
        (method, path, spec["paths"][path][method]["operationId"])
        for method, path in (
            ("get", "/api/v1/knowledge"),
            ("get", "/api/v1/knowledge/{id}"),
            ("post", "/api/v1/knowledge/{id}/docs"),
        )
    }


def test_the_server_wires_the_reader_only_with_a_database() -> None:
    assert server_main.knowledge_from_env({}) is None
    env = {"UTINIX_DATABASE_URL": "postgresql+psycopg://u:p@db.invalid/x"}
    assert server_main.knowledge_from_env(env) is not None
