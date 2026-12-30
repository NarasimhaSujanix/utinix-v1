"""The admin collection routes on Vault's fake: list, create, wizard and detail (AD-KN-01/02/03).

The caller comes from the dev principal (I-2); the fake applies the policies' rules (I-5).
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from utinix.api.app import create_app
from utinix.api.collections_admin import CONNECTORS_AVAILABLE, file_type_options, file_types
from utinix.keystone import Principal
from utinix.vault.fakes import FakeCollectionAdmin
from utinix.vault.ports import (
    Caller,
    CollectionDetailRow,
    CollectionDocumentRow,
    CollectionIntake,
    CollectionSettings,
    CollectionSummary,
    DepartmentInfo,
    GroupInfo,
    NewCollection,
    OwnerInfo,
)
from utinix_server import main as server_main
from utinix_server.main import collection_admin_from_env

LIST = "/admin/v1/collections"
WIZARD = "/admin/v1/collections/wizard"
ORG = uuid.uuid4()
USER = uuid.uuid4()
NAME = "Tariff orders of the commission"
BODY: dict[str, Any] = {
    "name": NAME,
    "description": "Orders and amendments",
    "groups": ["billing", "all-staff"],
    "sensitivity": "Internal",
}
GROUPS = {"all-staff": 120, "billing": 14, "hr": 9}
COMMERCIAL = uuid.uuid4()
OWNER = uuid.uuid4()  # another knowledge owner in the directory
CLERK = uuid.uuid4()  # a user with no writer's role


def _who(*roles: str, org_id: uuid.UUID = ORG, user_id: str = str(USER)) -> Principal:
    return Principal(user_id=user_id, org_id=org_id, groups=frozenset(), roles=frozenset(roles))


def _store() -> FakeCollectionAdmin:
    return FakeCollectionAdmin(
        org_id=ORG,
        groups_by_name=dict(GROUPS),
        users={USER: "Asha Rao", OWNER: "Bikash Das", CLERK: "Chitra Nayak"},
        departments_by_id={COMMERCIAL: "Commercial"},
        writers={USER: "Commercial", OWNER: ""},
    )


def _app(who: Principal | None, store: Any) -> FastAPI:
    app = create_app(collections=store)
    app.state.dev_principal = who
    return app


async def _call(app: FastAPI, method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


async def _create(app: FastAPI, body: dict[str, Any] | None = None) -> httpx.Response:
    return await _call(app, "POST", LIST, json=BODY if body is None else body)


# --------------------------------------------------------------------------- create, list, detail


@pytest.mark.parametrize("role", ["knowledge_owner", "platform_admin"])
async def test_a_created_collection_is_listed_and_readable(role: str) -> None:
    store = _store()
    app = _app(_who(role), store)

    created = await _create(app)
    assert created.status_code == 201, created.text
    row = created.json()
    collection_id = row.pop("id")
    assert uuid.UUID(collection_id) in store.rows
    last_sync = row.pop("lastSync")
    assert datetime.fromisoformat(last_sync).tzinfo is not None
    assert row == {
        "name": NAME,
        "department": "",
        "ownerId": str(USER),
        "owner": "Asha Rao",
        "docs": 0,
        "sensitivity": "Internal",
        "source": {"kind": "upload", "name": "Uploads"},
        "moreSources": 0,
        "refresh": "Manual",
        "reading": False,
    }

    listed = await _call(app, "GET", LIST)
    assert listed.status_code == 200
    view = listed.json()
    assert [item["id"] for item in view["items"]] == [collection_id]
    assert view["total"] == 1
    assert view["stats"] == [
        {"label": "Collections", "value": "1", "tone": "pri"},
        {"label": "Documents", "value": "0", "tone": "sec"},
        {"label": "Reading now", "value": "0", "tone": "mut"},
    ]

    detail = await _call(app, "GET", f"{LIST}/{collection_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert (body["id"], body["name"], body["description"]) == (
        collection_id,
        NAME,
        "Orders and amendments",
    )
    assert (body["sensitivity"], body["groups"], body["access"]) == (
        "Internal",
        ["billing", "all-staff"],
        "Groups",
    )
    assert (body["ownerId"], body["owner"], body["firstRead"]) == (str(USER), "Asha Rao", None)
    assert body["documents"] == []
    assert body["syncs"] == body["usedBy"] == []
    assert body["quality"] == {"stats": [], "bars": [], "low": [], "kinds": [], "scripts": []}
    assert body["sources"] == [
        {
            "index": 0,
            "kind": "upload",
            "label": "Uploads",
            "path": "",
            "schedule": "Manual",
            "last": last_sync,
            "status": "Ready",
            "files": 0,
            "permissions": "Collection groups",
            "signsInAs": "",
            "credentials": "",
            "changeDetection": "",
        }
    ]


@pytest.mark.parametrize(
    ("sensitivity", "privacy_class"),
    [("Public", "PUB"), ("Internal", "ORG"), ("Restricted", "RST")],
)
async def test_the_sensitivity_maps_to_one_privacy_class(
    sensitivity: str, privacy_class: str
) -> None:
    store = _store()
    response = await _create(
        _app(_who("knowledge_owner"), store), {**BODY, "sensitivity": sensitivity}
    )
    assert (response.status_code, response.json()["sensitivity"]) == (201, sensitivity)
    assert next(iter(store.rows.values())).summary.privacy_class == privacy_class


WIZARD_BODY: dict[str, Any] = {
    **BODY,
    "department": str(COMMERCIAL),
    "ownerId": str(OWNER),
    "fileTypes": ["PDF", "Word"],
    "exclude": "*draft*, */Archive/*, ~$*, *draft*",
    "maxFileMb": 50,
    "duplicates": "Keep one copy",
    "pii": "Hold for the owner's review",
    "profile": "Knowledge",
    "effectiveFrom": "I set it per file",
}


async def test_every_wizard_step_is_stored_and_shown_on_the_collection() -> None:
    store = _store()
    app = _app(_who("knowledge_owner"), store)
    response = await _create(app, WIZARD_BODY)
    assert response.status_code == 201, response.text
    row = response.json()
    assert (row["department"], row["ownerId"], row["owner"]) == (
        "Commercial",
        str(OWNER),
        "Bikash Das",
    )
    found = store.rows[uuid.UUID(row["id"])]
    assert found.settings == CollectionSettings(
        include_extensions=("docx", "pdf"),
        exclude_patterns=("*draft*", "*/Archive/*", "~$*"),
        max_file_bytes=50 * 1024 * 1024,
        skip_duplicates=True,
        personal_data="hold",
        reading_profile="knowledge",
        effective_from_rule="per_file",
    )
    assert found.sources == ["upload"]

    detail = (await _call(app, "GET", f"{LIST}/{row['id']}")).json()
    assert (detail["department"], detail["departmentId"]) == ("Commercial", str(COMMERCIAL))
    assert detail["includes"] == {
        "fileTypes": ["PDF", "Word"],
        "exclude": "*draft*, */Archive/*, ~$*",
        "maxFileMb": 50,
        "duplicates": "Keep one copy",
    }
    assert (detail["pii"], detail["profile"], detail["effectiveFrom"]) == (
        "Hold for the owner's review",
        "Knowledge",
        "I set it per file",
    )
    assert (detail["access"], detail["ownerUploads"]) == ("Groups", False)
    assert detail["refresh"] == "Uploads don't need a refresh"
    assert "newer version" in detail["versions"]


async def test_a_body_without_the_wizards_steps_keeps_the_old_defaults() -> None:
    store = _store()
    app = _app(_who("knowledge_owner"), store)
    created = (await _create(app)).json()
    assert store.rows[uuid.UUID(created["id"])].settings == CollectionSettings()
    detail = (await _call(app, "GET", f"{LIST}/{created['id']}")).json()
    assert detail["includes"] == {
        "fileTypes": file_types(),
        "exclude": "",
        "maxFileMb": 200,
        "duplicates": "Keep all",
    }
    assert (detail["pii"], detail["effectiveFrom"], detail["department"]) == (
        "Mask and publish",
        "The document's own date, else when it is read",
        "",
    )


async def test_choosing_every_file_type_stores_no_list() -> None:
    store = _store()
    response = await _create(
        _app(_who("knowledge_owner"), store), {**BODY, "fileTypes": file_types()}
    )
    assert store.rows[uuid.UUID(response.json()["id"])].settings.include_extensions == ()


async def test_the_fields_this_phase_has_no_use_for_are_ignored() -> None:
    store = _store()
    wizard = {
        **BODY,
        "sources": [{"kind": "sharepoint", "path": "/sites/x", "files": 3}],
        "uploads": ["a.pdf"],
        "access": "Named people",
        "ownerUploads": True,
        "schedule": "Daily",
    }
    response = await _create(_app(_who("knowledge_owner"), store), wizard)
    assert response.status_code == 201, response.text
    row = response.json()
    assert (row["ownerId"], row["department"], row["refresh"]) == (str(USER), "", "Manual")
    assert (row["source"], row["moreSources"]) == ({"kind": "upload", "name": "Uploads"}, 0)
    assert next(iter(store.rows.values())).sources == ["upload"]


@pytest.mark.parametrize("owner", [None, "", str(USER)])
async def test_the_creator_owns_the_collection_unless_another_owner_is_chosen(
    owner: str | None,
) -> None:
    response = await _create(_app(_who("knowledge_owner"), _store()), {**BODY, "ownerId": owner})
    assert (response.status_code, response.json()["ownerId"]) == (201, str(USER))


async def test_the_name_is_trimmed_and_unique_in_any_case() -> None:
    store = _store()
    app = _app(_who("knowledge_owner"), store)
    first = await _create(app, {**BODY, "name": f"  {NAME}  "})
    assert (first.status_code, first.json()["name"]) == (201, NAME)
    again = await _create(app, {**BODY, "name": f" {NAME.upper()} "})
    assert (again.status_code, again.json()["code"]) == (409, "collection_name_taken")
    assert again.headers["content-type"] == "application/problem+json"
    assert NAME.upper() not in again.text
    assert len(store.rows) == 1


async def test_the_dev_principals_name_becomes_a_stable_owner_id() -> None:
    store = _store()
    response = await _create(_app(_who("knowledge_owner", user_id="dev"), store), BODY)
    assert response.json()["ownerId"] == str(uuid.uuid5(ORG, "dev"))


async def test_a_create_leaves_an_audit_row_with_ids_and_codes_and_never_logs_the_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = _store()
    with caplog.at_level(logging.DEBUG):
        response = await _create(_app(_who("knowledge_owner"), store))
    collection_id = response.json()["id"]
    assert store.outbox == [
        (
            "audit.collection_created",
            {
                "collection_id": collection_id,
                "privacy_class": "ORG",
                "group_count": 2,
                "actor_id": str(USER),
                "owner_id": str(USER),
                "department_id": None,
                "personal_data": "mask",
                "effective_from_rule": "document",
                "skip_duplicates": False,
                "extension_count": 0,
                "pattern_count": 0,
            },
        )
    ]
    for text in (json.dumps(store.outbox), caplog.text):
        assert NAME not in text
        assert "Orders and amendments" not in text
        assert "billing" not in text


# --------------------------------------------------------------------------- who may


@pytest.mark.parametrize(
    ("who", "status"),
    [(None, 401), (_who(), 403), (_who("employee"), 403), (_who("auditor"), 403)],
)
async def test_only_knowledge_writers_may_create(who: Principal | None, status: int) -> None:
    store = _store()
    response = await _create(_app(who, store))
    assert response.status_code == status
    assert not store.rows
    assert not store.outbox


@pytest.mark.parametrize("path", [LIST, WIZARD, f"{LIST}/{uuid.uuid4()}"])
@pytest.mark.parametrize(("who", "status"), [(None, 401), (_who(), 403), (_who("employee"), 403)])
async def test_only_knowledge_readers_may_read(
    path: str, who: Principal | None, status: int
) -> None:
    response = await _call(_app(who, _store()), "GET", path)
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"


async def test_an_auditor_reads_but_does_not_write() -> None:
    store = _store()
    await _create(_app(_who("knowledge_owner"), store))
    app = _app(_who("auditor"), store)
    listed = await _call(app, "GET", LIST)
    assert (listed.status_code, listed.json()["total"]) == (200, 1)
    collection_id = listed.json()["items"][0]["id"]
    assert (await _call(app, "GET", f"{LIST}/{collection_id}")).status_code == 200
    assert (await _call(app, "GET", WIZARD)).status_code == 200


async def test_another_organisations_collection_is_not_found() -> None:
    store = _store()
    created = await _create(_app(_who("knowledge_owner"), store))
    collection_id = created.json()["id"]
    outsider = _app(_who("platform_admin", org_id=uuid.uuid4()), store)
    detail = await _call(outsider, "GET", f"{LIST}/{collection_id}")
    assert (detail.status_code, detail.json()["code"]) == (404, "collection_not_found")
    assert (await _call(outsider, "GET", LIST)).json()["items"] == []


@pytest.mark.parametrize("collection_id", [str(uuid.uuid4()), "not-a-uuid", "0"])
async def test_an_unknown_collection_is_a_404(collection_id: str) -> None:
    response = await _call(
        _app(_who("knowledge_owner"), _store()), "GET", f"{LIST}/{collection_id}"
    )
    assert (response.status_code, response.json()["code"]) == (404, "collection_not_found")


# --------------------------------------------------------------------------- what is refused


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"name": ""}, "invalid_name"),
        ({"name": "   "}, "invalid_name"),
        ({"name": "n" * 121}, "invalid_name"),
        ({"description": "d" * 501}, "invalid_description"),
        ({"groups": []}, "groups_required"),
        ({"groups": ["  "]}, "groups_required"),
        ({"groups": ["billing", "secret-cabal"]}, "unknown_groups"),
        ({"groups": ["billing,hr"]}, "unknown_groups"),
        ({"groups": [f"g{i}" for i in range(65)]}, "invalid_collection"),
        ({"groups": "billing"}, "invalid_collection"),
        ({"sensitivity": "Secret"}, "invalid_collection"),
        ({"sensitivity": "ORG"}, "invalid_collection"),
        ({"name": 7}, "invalid_collection"),
        ({"department": str(uuid.uuid4())}, "unknown_department"),
        ({"department": "Commercial"}, "unknown_department"),
        ({"ownerId": str(CLERK)}, "invalid_owner"),
        ({"ownerId": str(uuid.uuid4())}, "invalid_owner"),
        ({"ownerId": "Asha"}, "invalid_owner"),
        ({"fileTypes": []}, "file_types_required"),
        ({"fileTypes": ["PDF", "EXE"]}, "invalid_file_types"),
        ({"exclude": ", ".join(f"*{i}*" for i in range(21))}, "invalid_exclude"),
        ({"exclude": "a" * 101}, "invalid_exclude"),
        ({"exclude": "bad\tpattern"}, "invalid_exclude"),
        ({"maxFileMb": 0}, "invalid_collection"),
        ({"maxFileMb": 201}, "invalid_collection"),
        ({"duplicates": "Keep two"}, "invalid_collection"),
        ({"pii": "Unmask"}, "invalid_collection"),
        ({"profile": "Chat"}, "invalid_collection"),
        ({"effectiveFrom": "Tomorrow"}, "invalid_collection"),
    ],
)
async def test_a_body_that_breaks_a_rule_is_a_400_naming_the_rule(
    change: dict[str, Any], code: str
) -> None:
    store = _store()
    response = await _create(_app(_who("knowledge_owner"), store), {**BODY, **change})
    assert (response.status_code, response.json()["code"]) == (400, code), response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert "secret-cabal" not in response.text
    assert not store.rows


@pytest.mark.parametrize("missing", ["name", "groups", "sensitivity"])
async def test_a_required_field_left_out_is_a_400(missing: str) -> None:
    body = {key: value for key, value in BODY.items() if key != missing}
    response = await _create(_app(_who("knowledge_owner"), _store()), body)
    assert (response.status_code, response.json()["code"]) == (400, "invalid_collection")
    assert missing in response.json()["detail"]


async def test_a_description_is_optional_and_a_blank_one_is_none() -> None:
    store = _store()
    app = _app(_who("knowledge_owner"), store)
    body = {key: value for key, value in BODY.items() if key != "description"}
    assert (await _create(app, body)).status_code == 201
    blank = await _create(app, {**BODY, "name": "Second", "description": "   "})
    detail = await _call(app, "GET", f"{LIST}/{blank.json()['id']}")
    assert detail.json()["description"] == ""


async def test_repeated_groups_are_kept_once() -> None:
    store = _store()
    app = _app(_who("knowledge_owner"), store)
    created = await _create(app, {**BODY, "groups": ["billing", " billing", "hr"]})
    detail = await _call(app, "GET", f"{LIST}/{created.json()['id']}")
    assert detail.json()["groups"] == ["billing", "hr"]


@pytest.mark.parametrize("content", [b"[1, 2]", b"not json", b'"name"', b"\xff\xfe"])
async def test_a_body_that_is_not_a_json_object_is_a_400(content: bytes) -> None:
    response = await _call(
        _app(_who("knowledge_owner"), _store()),
        "POST",
        LIST,
        content=content,
        headers={"Content-Type": "application/json"},
    )
    assert (response.status_code, response.json()["code"]) == (400, "invalid_body")


# --------------------------------------------------------------------------- the wizard


async def test_the_wizard_offers_the_directory_and_what_lens_really_does() -> None:
    response = await _call(_app(_who("knowledge_owner"), _store()), "GET", WIZARD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["groups"] == [
        {"name": "all-staff", "members": 120},
        {"name": "billing", "members": 14},
        {"name": "hr", "members": 9},
    ]
    assert body["departmentOptions"] == [{"id": str(COMMERCIAL), "name": "Commercial"}]
    assert body["departments"] == ["Commercial"]
    assert body["owners"] == [
        {"id": str(USER), "name": "Asha Rao", "department": "Commercial"},
        {"id": str(OWNER), "name": "Bikash Das", "department": ""},
    ]
    assert body["sensitivities"] == ["Public", "Internal", "Restricted"]
    assert body["fileTypes"] == file_types()
    assert {"PDF", "Word", "Excel", "Text"} <= set(body["fileTypes"])
    options = {o["label"]: o["extensions"] for o in body["fileTypeOptions"]}
    assert (options["PDF"], options["Word"], options["JPEG image"]) == (
        ["pdf"],
        ["docx"],
        ["jpg", "jpeg"],
    )
    assert [o.label for o in file_type_options()] == body["fileTypes"]
    assert body["maxFileMb"] == 200
    assert body["piiRules"] == ["Mask and publish", "Hold for the owner's review"]
    assert body["profiles"] == ["Knowledge"]
    assert body["effectiveFrom"] == [
        "The document's own date, else when it is read",
        "Upload date",
        "I set it per file",
    ]
    for empty in (
        "schedules",
        "sharepointSites",
        "sharepointLibraries",
        "driveFolders",
        "eofficeCategories",
        "sampleFiles",
    ):
        assert body[empty] == [], empty


async def test_the_wizard_lists_all_six_sources_and_only_uploads_are_available() -> None:
    body = (await _call(_app(_who("knowledge_owner"), _store()), "GET", WIZARD)).json()
    tiles = {t["kind"]: t for t in body["sourceTypes"]}
    assert list(tiles) == ["upload", "sharepoint", "gdrive", "share", "eoffice", "web"]
    assert (tiles["upload"]["available"], tiles["upload"]["connector"]) == (True, "")
    for kind in ("sharepoint", "gdrive", "share", "eoffice", "web"):
        assert (tiles[kind]["available"], tiles[kind]["connector"]) == (False, "Not connected")
    assert frozenset() == CONNECTORS_AVAILABLE, "no connector is built in this phase"


# --------------------------------------------------------------------------- documents


async def test_the_detail_lists_documents_and_jobs_newest_first() -> None:
    store = _store()
    app = _app(_who("knowledge_owner"), store)
    collection_id = uuid.UUID((await _create(app)).json()["id"])
    now = datetime.now(UTC)
    store.add_document(
        collection_id,
        CollectionDocumentRow(
            name="Tariff order 2025",
            source_ext="pdf",
            version_no=2,
            state="live",
            effective_from=date(2025, 4, 1),
            page_count=60,
            failure_code=None,
            at=now - timedelta(days=2),
        ),
    )
    store.add_document(
        collection_id,
        CollectionDocumentRow(
            name="scan.pdf",
            source_ext="pdf",
            version_no=None,
            state="failed",
            effective_from=None,
            page_count=None,
            failure_code="corrupt",
            at=now - timedelta(days=1),
        ),
    )
    store.add_document(
        collection_id,
        CollectionDocumentRow(
            name="",
            source_ext=None,
            version_no=None,
            state="processing",
            effective_from=None,
            page_count=None,
            failure_code=None,
            at=now,
        ),
    )

    detail = (await _call(app, "GET", f"{LIST}/{collection_id}")).json()
    assert detail["documents"] == [
        {
            "index": 0,
            "name": "",
            "type": "—",
            "path": "",
            "version": "—",
            "status": "Processing",
            "effective": "",
            "pages": 0,
            "quality": 0,
            "tables": 0,
            "note": "",
            "addedBy": "",
        },
        {
            "index": 1,
            "name": "scan.pdf",
            "type": "PDF",
            "path": "",
            "version": "—",
            "status": "Failed",
            "effective": "",
            "pages": 0,
            "quality": 0,
            "tables": 0,
            "note": "corrupt",
            "addedBy": "",
        },
        {
            "index": 2,
            "name": "Tariff order 2025",
            "type": "PDF",
            "path": "",
            "version": "v2",
            "status": "Live",
            "effective": "2025-04-01",
            "pages": 60,
            "quality": 0,
            "tables": 0,
            "note": "",
            "addedBy": "",
        },
    ]
    assert detail["stats"] == [
        {"label": "Documents", "value": "1", "tone": "pri"},
        {"label": "Processing", "value": "1", "tone": "warn"},
        {"label": "Needs attention", "value": "1", "tone": "err"},
    ]
    assert detail["sources"][0]["files"] == 1

    row = (await _call(app, "GET", LIST)).json()["items"][0]
    assert (row["docs"], row["reading"]) == (1, True)


# --------------------------------------------------------------------------- the store


@pytest.mark.parametrize(("method", "path"), [("GET", LIST), ("GET", WIZARD), ("POST", LIST)])
async def test_without_a_store_the_routes_say_so(method: str, path: str) -> None:
    response = await _call(_app(_who("knowledge_owner"), None), method, path, json=BODY)
    assert (response.status_code, response.json()["code"]) == (503, "collections_unavailable")


async def test_without_a_store_a_detail_is_a_503_too() -> None:
    response = await _call(_app(_who("knowledge_owner"), None), "GET", f"{LIST}/{uuid.uuid4()}")
    assert (response.status_code, response.json()["code"]) == (503, "collections_unavailable")


class _DownStore:
    async def collections(self, caller: Caller) -> list[CollectionSummary]:
        raise ConnectionError

    async def collection(self, caller: Caller, collection_id: uuid.UUID) -> CollectionDetailRow:
        raise ConnectionError

    async def create(self, caller: Caller, new: NewCollection) -> CollectionSummary:
        raise ConnectionError

    async def groups(self, caller: Caller) -> list[GroupInfo]:
        raise ConnectionError

    async def departments(self, caller: Caller) -> list[DepartmentInfo]:
        raise ConnectionError

    async def owners(self, caller: Caller) -> list[OwnerInfo]:
        raise ConnectionError

    async def intake(
        self, caller: Caller, collection_ref: str, object_id: uuid.UUID
    ) -> CollectionIntake | None:
        raise ConnectionError


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", LIST), ("GET", WIZARD), ("POST", LIST), ("GET", f"{LIST}/{uuid.uuid4()}")],
)
async def test_a_store_that_is_down_is_a_503(method: str, path: str) -> None:
    response = await _call(_app(_who("knowledge_owner"), _DownStore()), method, path, json=BODY)
    assert (response.status_code, response.json()["code"]) == (503, "collections_unavailable")


class _StaleRoles(_DownStore):
    async def create(self, caller: Caller, new: NewCollection) -> CollectionSummary:
        raise PermissionError


async def test_a_refusal_in_sql_is_a_403() -> None:
    response = await _create(_app(_who("knowledge_owner"), _StaleRoles()))
    assert (response.status_code, response.json()["code"]) == (403, "forbidden")


# --------------------------------------------------------------------------- the fake's rules


async def test_the_fake_refuses_a_caller_without_a_writers_role() -> None:
    store = _store()
    caller = Caller(ORG, USER, frozenset({"auditor"}))
    new = NewCollection(name=NAME, privacy_class="ORG", audience=("billing",))
    with pytest.raises(PermissionError):
        await store.create(caller, new)
    with pytest.raises(PermissionError):
        await store.create(Caller(ORG, None, frozenset({"knowledge_owner"})), new)
    assert not store.rows


async def test_the_fake_refuses_an_unknown_department_and_an_owner_without_the_role() -> None:
    store = _store()
    caller = Caller(ORG, USER, frozenset({"knowledge_owner"}))
    base = NewCollection(name=NAME, privacy_class="ORG", audience=("billing",))
    with pytest.raises(ValueError, match="department"):
        await store.create(caller, replace(base, department_id=uuid.uuid4()))
    with pytest.raises(ValueError, match="owner"):
        await store.create(caller, replace(base, owner_user_id=CLERK))
    with pytest.raises(ValueError, match="extension"):
        await store.create(
            caller, replace(base, settings=CollectionSettings(include_extensions=(".pdf",)))
        )
    assert not store.rows


async def test_the_fake_shows_nothing_to_a_caller_without_a_readers_role() -> None:
    store = _store()
    owner = Caller(ORG, USER, frozenset({"knowledge_owner"}))
    created = await store.create(
        owner, NewCollection(name=NAME, privacy_class="ORG", audience=("billing",))
    )
    nobody = Caller(ORG, USER, frozenset({"employee"}))
    assert await store.collections(nobody) == []
    assert await store.collection(nobody, created.id) is None


# --------------------------------------------------------------------------- the wiring


def test_the_api_has_no_collection_store_without_a_database() -> None:
    assert collection_admin_from_env({}) is None


def test_the_api_builds_its_collection_store_from_the_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    admin = object()

    def fake_engine(url: str) -> str:
        opened.append(url)
        return "engine"

    def fake_admin(engine: object) -> object:
        assert engine == "engine"
        return admin

    monkeypatch.setattr(server_main.vault, "create_engine", fake_engine)
    monkeypatch.setattr(server_main.vault, "create_collection_admin", fake_admin)
    assert collection_admin_from_env({"UTINIX_DATABASE_URL": "postgresql+psycopg://x/y"}) is admin
    assert opened == ["postgresql+psycopg://x/y"]
