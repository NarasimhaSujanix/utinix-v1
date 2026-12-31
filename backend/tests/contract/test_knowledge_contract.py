"""The chat app's knowledge reads against contracts/openapi/chat.yaml, the source of truth."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import yaml
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from utinix.api import knowledge as k
from utinix.api import knowledge_suggestions as ks
from utinix.api.app import create_app
from utinix.api.knowledge_uploads import KnowledgeFiles
from utinix.keystone import Principal
from utinix.vault.fakes import FakeKnowledgeReader
from utinix.vault.ports import PublishedDocument, PublishedReading, ReadableCollection

REPO = Path(__file__).resolve().parents[3]
CHAT = REPO / "contracts" / "openapi" / "chat.yaml"
LIST = "/api/v1/knowledge"
DETAIL = "/api/v1/knowledge/{id}"
DOCS = "/api/v1/knowledge/{id}/docs"
ORG = uuid.uuid4()
NOW = datetime(2026, 12, 30, 6, 0, tzinfo=UTC)


def _spec() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(CHAT.read_text(encoding="utf-8")))


def _errors(schema_name: str, body: object) -> list[str]:
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": _spec()["components"]}
    validator: Any = Draft202012Validator(schema)  # jsonschema's stubs leave iter_errors untyped
    return [error.message for error in validator.iter_errors(body)]


@pytest.mark.parametrize(
    ("schema_name", "model"),
    [
        ("UserRef", k.UserRef),
        ("KnowledgeSource", k.KnowledgeSource),
        ("KnowledgeDoc", k.KnowledgeDoc),
        ("KnowledgeCollection", k.KnowledgeCollection),
        ("KnowledgePage", k.KnowledgePage),
        ("KnowledgeDocPage", k.KnowledgeDocPage),
        ("KnowledgeReviewed", ks.KnowledgeReviewed),
    ],
)
def test_every_hand_written_model_fits_the_contract_schema(
    schema_name: str, model: type[BaseModel]
) -> None:
    declared = _spec()["components"]["schemas"][schema_name]
    # Only declared fields are sent, and every required one is always sent.
    assert set(model.model_fields) <= set(declared["properties"]), schema_name
    always = {name for name, f in model.model_fields.items() if f.is_required()}
    assert set(declared.get("required", [])) <= always, schema_name


def test_the_router_serves_exactly_the_contract_reads() -> None:
    paths = _spec()["paths"]
    declared = {(path, "GET", paths[path]["get"]["operationId"]) for path in (LIST, DETAIL, DOCS)}
    routes = {
        (r.path, method, r.operation_id)
        for r in k.build_router(None).routes
        if isinstance(r, APIRoute)
        for method in r.methods or ()
    }
    assert routes == declared


def test_the_suggestions_router_serves_exactly_the_contract_operations() -> None:
    paths = _spec()["paths"]
    declared = {
        (path, method.upper(), paths[path][method]["operationId"])
        for path, method in (
            (ks.SUGGEST_PATH, "post"),
            (ks.REVIEW_PATH, "post"),
            (ks.CONTENT_PATH, "get"),
        )
    }
    routes = {
        (r.path, method, r.operation_id)
        for r in ks.build_router(None, None, KnowledgeFiles(None)).routes
        if isinstance(r, APIRoute)
        for method in r.methods or ()
    }
    assert routes == declared


def test_a_decision_is_the_one_the_contract_declares() -> None:
    operation = _spec()["paths"][ks.REVIEW_PATH]["post"]
    declared = operation["requestBody"]["content"]["application/json"]["schema"]
    model = ks.KnowledgeDecision.model_json_schema()
    assert set(model["properties"]) == set(declared["properties"])
    assert model["required"] == declared["required"]
    assert model["properties"]["decision"]["enum"] == declared["properties"]["decision"]["enum"]


def test_every_read_declares_its_refusals() -> None:
    paths = _spec()["paths"]
    for path in (LIST, DETAIL, DOCS):
        assert {"200", "401", "503"} <= set(paths[path]["get"]["responses"]), path
    for path in (DETAIL, DOCS):
        assert "404" in paths[path]["get"]["responses"], path


def _app(store: FakeKnowledgeReader | None) -> Any:
    app = create_app(knowledge=store)
    app.state.dev_principal = Principal(
        user_id=str(uuid.uuid4()), org_id=ORG, groups=frozenset({"billing"})
    )
    return app


async def test_every_answer_validates_against_its_schema() -> None:
    store = FakeKnowledgeReader(org_id=ORG)
    collection = ReadableCollection(
        id=uuid.uuid4(),
        name="Tariff orders",
        privacy_class="RST",
        owner_user_id=uuid.uuid4(),
        owner_name="Asha Rao",
        documents=0,
        updated_at=NOW,
    )
    store.add_collection(collection, frozenset({"billing"}))
    store.add_document(
        collection.id,
        PublishedDocument(
            id=uuid.uuid4(),
            title="Tariff order",
            version_no=1,
            effective_from=NOW,
            page_count=None,
            published_at=NOW,
            reading=PublishedReading(parts=7, clean=6, tables=2, tables_clean=1, to_check=3),
        ),
    )
    transport = httpx.ASGITransport(app=_app(store))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        answers = {
            "KnowledgePage": await client.get(LIST),
            "KnowledgeCollection": await client.get(f"{LIST}/{collection.id}"),
            "KnowledgeDocPage": await client.get(f"{LIST}/{collection.id}/docs"),
        }
        for schema_name, response in answers.items():
            assert response.status_code == 200, response.text
            assert _errors(schema_name, response.json()) == [], schema_name
        read = answers["KnowledgeCollection"].json()
        assert (read["quality"], read["docs"][0]["quality"], read["docs"][0]["toCheck"]) == (
            [85, 50],
            85,
            3,
        )
        missing = await client.get(f"{LIST}/{uuid.uuid4()}")
        assert missing.status_code == 404
        assert _errors("Problem", missing.json()) == []


async def test_a_503_validates_against_problem() -> None:
    transport = httpx.ASGITransport(app=_app(None))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(LIST)
    assert response.status_code == 503
    assert _errors("Problem", response.json()) == []
