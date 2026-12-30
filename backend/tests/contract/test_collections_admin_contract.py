"""The admin collection routes against contracts/openapi/admin.yaml, the source of truth."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast, get_args

import httpx
import pytest
import yaml
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from utinix.api import collections_admin as c
from utinix.api.app import create_app
from utinix.keystone import Principal
from utinix.vault.fakes import FakeCollectionAdmin, FakeStoredObject
from utinix.vault.ports import (
    Caller,
    CollectionDocumentRow,
    CollectionDocumentState,
    CollectionSettings,
    NewCollection,
)

REPO = Path(__file__).resolve().parents[3]
ADMIN = REPO / "contracts" / "openapi" / "admin.yaml"
LIST = "/admin/v1/collections"
WIZARD = "/admin/v1/collections/wizard"
DETAIL = "/admin/v1/collections/{collectionId}"
ORG = uuid.uuid4()
BODY = {"name": "Safety circulars", "groups": ["safety"], "sensitivity": "Restricted"}


def _spec() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))


def _errors(schema_name: str, body: object) -> list[str]:
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": _spec()["components"]}
    validator: Any = Draft202012Validator(schema)  # jsonschema's stubs leave iter_errors untyped
    return [error.message for error in validator.iter_errors(body)]


@pytest.mark.parametrize(
    ("schema_name", "model"),
    [
        ("Stat", c.Stat),
        ("CollectionSourceRef", c.CollectionSourceRef),
        ("CollectionRow", c.CollectionRow),
        ("CollectionsView", c.CollectionsView),
        ("SourceType", c.SourceType),
        ("WizardDepartment", c.WizardDepartment),
        ("FileTypeOption", c.FileTypeOption),
        ("CollectionIncludes", c.CollectionIncludes),
        ("WizardGroup", c.WizardGroup),
        ("WizardOwner", c.WizardOwner),
        ("CollectionWizard", c.CollectionWizard),
        ("CollectionSource", c.CollectionSource),
        ("CollectionDoc", c.CollectionDoc),
        ("QualityBar", c.QualityBar),
        ("LowPage", c.LowPage),
        ("KindQuality", c.KindQuality),
        ("CollectionQuality", c.CollectionQuality),
        ("CollectionSync", c.CollectionSync),
        ("UsedBy", c.UsedBy),
        ("CollectionDetail", c.CollectionDetail),
    ],
)
def test_every_hand_written_model_matches_the_contract_schema(
    schema_name: str, model: type[BaseModel]
) -> None:
    declared = _spec()["components"]["schemas"][schema_name]
    assert set(declared["properties"]) == set(model.model_fields), schema_name
    assert set(declared["required"]) == set(model.model_fields), schema_name


def test_the_create_body_reads_the_declared_fields_and_requires_the_same() -> None:
    declared = _spec()["components"]["schemas"]["CollectionCreate"]
    assert set(declared["properties"]) == set(c.CollectionCreate.model_fields)
    required = {name for name, f in c.CollectionCreate.model_fields.items() if f.is_required()}
    assert set(declared["required"]) == required
    assert declared["additionalProperties"] is True, "the wizard's other fields are ignored"
    assert declared["properties"]["sensitivity"]["enum"] == ["Public", "Internal", "Restricted"]
    properties = declared["properties"]
    assert properties["pii"]["enum"] == list(get_args(c.PiiLabel))
    assert properties["profile"]["enum"] == list(get_args(c.ProfileLabel))
    assert properties["effectiveFrom"]["enum"] == list(get_args(c.EffectiveFromLabel))
    assert properties["duplicates"]["enum"] == list(get_args(c.Duplicates))
    assert properties["maxFileMb"]["maximum"] == 200


def test_the_source_kinds_and_the_includes_match_the_contract() -> None:
    schemas = _spec()["components"]["schemas"]
    assert schemas["SourceType"]["properties"]["kind"]["enum"] == list(get_args(c.SourceKind))
    duplicates = schemas["CollectionIncludes"]["properties"]["duplicates"]["enum"]
    assert duplicates == list(get_args(c.Duplicates))


def test_the_router_serves_exactly_the_contract_operations() -> None:
    paths = _spec()["paths"]
    declared = {
        (path, method.upper(), op["operationId"])
        for path in (LIST, WIZARD, DETAIL)
        for method, op in paths[path].items()
    }
    routes = {
        (r.path, method, r.operation_id)
        for r in c.build_router(None).routes
        if isinstance(r, APIRoute)
        for method in r.methods or ()
    }
    assert routes == declared


def test_the_wizard_route_comes_before_the_detail_route() -> None:
    order = [r.path for r in c.build_router(None).routes if isinstance(r, APIRoute)]
    assert order.index(WIZARD) < order.index(DETAIL)


def test_every_route_declares_its_refusals() -> None:
    paths = _spec()["paths"]
    for path in (LIST, WIZARD, DETAIL):
        for operation in paths[path].values():
            assert {"401", "403", "503"} <= set(operation["responses"]), path
    assert {"400", "409"} <= set(paths[LIST]["post"]["responses"])
    assert "404" in paths[DETAIL]["get"]["responses"]


def _app(store: FakeCollectionAdmin | None) -> Any:
    app = create_app(collections=store)
    app.state.dev_principal = Principal(
        user_id=str(uuid.uuid4()),
        org_id=ORG,
        groups=frozenset(),
        roles=frozenset({"knowledge_owner"}),
    )
    return app


async def test_every_answer_validates_against_its_schema() -> None:
    department = uuid.uuid4()
    store = FakeCollectionAdmin(
        org_id=ORG,
        groups_by_name={"safety": 40},
        departments_by_id={department: "Operations"},
    )
    transport = httpx.ASGITransport(app=_app(store))
    wizard = {
        **BODY,
        "department": str(department),
        "fileTypes": ["PDF"],
        "exclude": "*draft*",
        "maxFileMb": 50,
        "duplicates": "Keep one copy",
        "pii": "Hold for the owner's review",
        "profile": "Knowledge",
        "effectiveFrom": "Upload date",
    }
    assert _errors("CollectionCreate", wizard) == []
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(LIST, json=wizard)
        assert created.status_code == 201, created.text
        assert _errors("CollectionRow", created.json()) == []
        collection_id = created.json()["id"]
        cases: list[tuple[CollectionDocumentState, int | None]] = [
            ("live", 3),
            ("held", 1),
            ("processing", None),
        ]
        for state, version in cases:
            store.add_document(
                uuid.UUID(collection_id),
                CollectionDocumentRow(
                    name="Circular",
                    source_ext="docx",
                    version_no=version,
                    state=state,
                    effective_from=date(2026, 1, 1) if version else None,
                    page_count=4 if version else None,
                    failure_code="low_quality" if state == "held" else None,
                    at=datetime.now(UTC),
                ),
            )
        answers = {
            "CollectionsView": await client.get(LIST),
            "CollectionWizard": await client.get(WIZARD),
            "CollectionDetail": await client.get(f"{LIST}/{collection_id}"),
        }
        for schema_name, response in answers.items():
            assert response.status_code == 200, response.text
            assert _errors(schema_name, response.json()) == [], schema_name
        refused = await client.post(LIST, json=BODY)
        assert refused.status_code == 409
        assert _errors("Problem", refused.json()) == []
        missing = await client.get(f"{LIST}/{uuid.uuid4()}")
        assert missing.status_code == 404
        assert _errors("Problem", missing.json()) == []


async def test_a_503_validates_against_problem() -> None:
    transport = httpx.ASGITransport(app=_app(None))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(LIST)
    assert response.status_code == 503
    assert _errors("Problem", response.json()) == []


def test_create_ingestion_declares_every_collection_refusal() -> None:
    responses = _spec()["paths"]["/admin/v1/ingestions"]["post"]["responses"]
    for status_code, code in [
        ("409", "collection_duplicate"),
        ("413", "collection_file_too_large"),
        ("415", "collection_file_type"),
        ("422", "collection_file_excluded"),
        ("422", "effective_date_required"),
    ]:
        assert code in responses[status_code]["description"], code


def test_every_create_refusal_code_is_declared() -> None:
    described = _spec()["paths"][LIST]["post"]["responses"]["400"]["description"]
    for code in (
        "unknown_department",
        "invalid_owner",
        "file_types_required",
        "invalid_file_types",
        "invalid_exclude",
    ):
        assert code in described, code


async def test_a_collection_refusal_validates_against_problem() -> None:
    store = FakeCollectionAdmin(org_id=ORG, groups_by_name={"safety": 40})
    caller = Caller(ORG, uuid.uuid4(), frozenset({"knowledge_owner"}))
    created = await store.create(
        caller,
        NewCollection(
            name="Safety",
            privacy_class="ORG",
            audience=("safety",),
            settings=CollectionSettings(include_extensions=("pdf",)),
        ),
    )
    object_id = uuid.uuid4()
    store.objects[object_id] = FakeStoredObject(10, "text/plain", "b" * 64)
    transport = httpx.ASGITransport(app=_app(store))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/admin/v1/ingestions",
            json={"collection_id": str(created.id), "object_ref": str(object_id)},
            headers={"Idempotency-Key": "contract-key-1"},
        )
    assert (response.status_code, response.json()["code"]) == (415, "collection_file_type")
    assert _errors("Problem", response.json()) == []
