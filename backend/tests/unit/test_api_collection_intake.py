"""A collection's "What to include" settings, enforced when a file is ingested (AD-KN-02).

`admit_file` is the pure rule; the route tests run `POST /admin/v1/ingestions` against Vault's
fake collection store and Lens's fake job store, with the caller from the dev principal (I-2).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from utinix.api.app import create_app
from utinix.api.collections_admin import Refusal, admit_file
from utinix.api.wiring import build_ingestion_deps
from utinix.keystone import Principal
from utinix.lens.fakes import FakeJobStore
from utinix.vault.fakes import FakeCollectionAdmin, FakeStoredObject
from utinix.vault.ports import Caller, CollectionIntake, CollectionSettings, NewCollection

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MIB = 1024 * 1024
TODAY = date(2026, 12, 30)
ORG = uuid.uuid4()
USER = uuid.uuid4()
INGEST = "/admin/v1/ingestions"
SHA = "a" * 64


def _intake(
    media_type: str = PDF,
    size: int = MIB,
    *,
    duplicate: bool = False,
    settings: CollectionSettings | None = None,
) -> CollectionIntake:
    return CollectionIntake(
        collection_id=uuid.uuid4(),
        settings=settings or CollectionSettings(),
        size_bytes=size,
        media_type=media_type,
        duplicate=duplicate,
    )


def _refused(intake: CollectionIntake, filename: str | None) -> tuple[int, str]:
    with pytest.raises(Refusal) as caught:
        admit_file(intake, filename, None, TODAY)
    return caught.value.status_code, caught.value.code


def _admits(intake: CollectionIntake, filename: str | None, given: date | None = None) -> object:
    return admit_file(intake, filename, given, TODAY)


# --------------------------------------------------------------------------- the rule


def test_a_collection_made_before_the_wizard_admits_what_it_did() -> None:
    assert _admits(_intake(DOCX, 150 * MIB, duplicate=True), "draft.docx") is None


def test_the_type_is_judged_on_the_sniffed_type_and_the_extension() -> None:
    pdf_only = CollectionSettings(include_extensions=("pdf",))
    assert _admits(_intake(PDF, settings=pdf_only), "Tariff.PDF") is None
    assert _admits(_intake(PDF, settings=pdf_only), None) is None
    assert _refused(_intake(DOCX, settings=pdf_only), "order.docx") == (415, "collection_file_type")
    # A Word file renamed to .pdf is still a Word file, and a PDF named .docx is refused too.
    assert _refused(_intake(DOCX, settings=pdf_only), "order.pdf") == (415, "collection_file_type")
    assert _refused(_intake(PDF, settings=pdf_only), "order.docx") == (415, "collection_file_type")


def test_a_type_with_two_extensions_takes_either() -> None:
    jpeg = CollectionSettings(include_extensions=("jpeg", "jpg"))
    assert _admits(_intake("image/jpeg", settings=jpeg), "meter.jpg") is None
    assert _admits(_intake("image/jpeg", settings=jpeg), "meter.JPEG") is None


@pytest.mark.parametrize(
    ("filename", "left_out"),
    [
        ("Tariff DRAFT v2.pdf", True),
        ("~$tariff.docx", True),
        ("tariff.pdf", False),
        ("Archive.pdf", False),  # "*/Archive/*" names a folder; an upload has none
    ],
)
def test_leave_out_patterns_match_the_whole_name_in_any_case(filename: str, left_out: bool) -> None:
    patterns = CollectionSettings(exclude_patterns=("*draft*", "*/Archive/*", "~$*"))
    intake = _intake(settings=patterns)
    if left_out:
        assert _refused(intake, filename) == (422, "collection_file_excluded")
    else:
        assert _admits(intake, filename) is None


def test_the_largest_file_is_enforced_on_the_stored_size() -> None:
    capped = CollectionSettings(max_file_bytes=10 * MIB)
    assert _admits(_intake(size=10 * MIB, settings=capped), "a.pdf") is None
    assert _refused(_intake(size=10 * MIB + 1, settings=capped), "a.pdf") == (
        413,
        "collection_file_too_large",
    )


def test_keep_one_copy_refuses_bytes_already_in_the_collection() -> None:
    one_copy = CollectionSettings(skip_duplicates=True)
    assert _refused(_intake(duplicate=True, settings=one_copy), "a.pdf") == (
        409,
        "collection_duplicate",
    )
    assert _admits(_intake(duplicate=False, settings=one_copy), "a.pdf") is None


def test_where_the_effective_date_comes_from() -> None:
    given = date(2026, 4, 1)
    upload = _intake(settings=CollectionSettings(effective_from_rule="upload"))
    per_file = _intake(settings=CollectionSettings(effective_from_rule="per_file"))
    assert _admits(_intake(), "a.pdf") is None  # Lens reads it from the text
    assert _admits(upload, "a.pdf") == TODAY
    assert _admits(upload, "a.pdf", given) == given
    assert _admits(per_file, "a.pdf", given) == given
    assert _refused(per_file, "a.pdf") == (422, "effective_date_required")


def test_a_refusal_never_names_the_file() -> None:
    intake = _intake(settings=CollectionSettings(exclude_patterns=("*secret*",)))
    with pytest.raises(Refusal) as caught:
        admit_file(intake, "secret-memo.pdf", None, TODAY)
    assert b"secret" not in bytes(caught.value.response().body)


# --------------------------------------------------------------------------- the route


def _store() -> FakeCollectionAdmin:
    return FakeCollectionAdmin(org_id=ORG, groups_by_name={"billing": 3}, users={USER: "Asha"})


async def _collection(store: FakeCollectionAdmin, settings: CollectionSettings) -> uuid.UUID:
    caller = Caller(ORG, USER, frozenset({"knowledge_owner"}))
    created = await store.create(
        caller,
        NewCollection(
            name="Tariffs", privacy_class="ORG", audience=("billing",), settings=settings
        ),
    )
    return created.id


def _app(store: FakeCollectionAdmin) -> tuple[FastAPI, FakeJobStore]:
    deps = build_ingestion_deps()
    assert isinstance(deps.jobs, FakeJobStore)
    app = create_app(ingestion_deps=deps, collections=store)
    app.state.dev_principal = Principal(
        user_id=str(USER), org_id=ORG, groups=frozenset(), roles=frozenset({"knowledge_owner"})
    )
    return app, deps.jobs


async def _ingest(app: FastAPI, body: dict[str, Any], key: str | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            INGEST, json=body, headers={"Idempotency-Key": key or str(uuid.uuid4())}
        )


async def _setup(
    settings: CollectionSettings, stored: FakeStoredObject
) -> tuple[FastAPI, FakeJobStore, FakeCollectionAdmin, dict[str, Any]]:
    store = _store()
    collection_id = await _collection(store, settings)
    object_id = uuid.uuid4()
    store.objects[object_id] = stored
    app, jobs = _app(store)
    body = {"collection_id": str(collection_id), "object_ref": str(object_id)}
    return app, jobs, store, body


@pytest.mark.parametrize(
    ("settings", "stored", "filename", "status", "code"),
    [
        (
            CollectionSettings(include_extensions=("pdf",)),
            FakeStoredObject(MIB, DOCX, SHA),
            "order.docx",
            415,
            "collection_file_type",
        ),
        (
            CollectionSettings(exclude_patterns=("*draft*",)),
            FakeStoredObject(MIB, PDF, SHA),
            "Order DRAFT.pdf",
            422,
            "collection_file_excluded",
        ),
        (
            CollectionSettings(max_file_bytes=MIB),
            FakeStoredObject(MIB + 1, PDF, SHA),
            "order.pdf",
            413,
            "collection_file_too_large",
        ),
        (
            CollectionSettings(effective_from_rule="per_file"),
            FakeStoredObject(MIB, PDF, SHA),
            "order.pdf",
            422,
            "effective_date_required",
        ),
    ],
)
async def test_a_file_the_collection_does_not_take_is_a_typed_problem_and_no_job(  # noqa: PLR0913, PLR0917 - parametrised
    settings: CollectionSettings,
    stored: FakeStoredObject,
    filename: str,
    status: int,
    code: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app, jobs, _, body = await _setup(settings, stored)
    with caplog.at_level(logging.DEBUG):
        response = await _ingest(app, {**body, "filename": filename}, key="refused-key")
    assert (response.status_code, response.json()["code"]) == (status, code), response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert filename not in response.text
    assert filename not in caplog.text  # I-1
    assert await jobs.find_by_key("refused-key") is None


async def test_keep_one_copy_refuses_a_second_file_with_the_same_bytes() -> None:
    app, _, store, body = await _setup(
        CollectionSettings(skip_duplicates=True), FakeStoredObject(MIB, PDF, SHA)
    )
    first = await _ingest(app, {**body, "filename": "order.pdf"}, key="first-key-1")
    assert first.status_code == 202, first.text
    store.add_content(uuid.UUID(body["collection_id"]), SHA)  # what the first job holds
    # The same request again is a replay of the first job, not a duplicate of itself.
    replay = await _ingest(app, {**body, "filename": "order.pdf"}, key="first-key-1")
    assert (replay.status_code, replay.json()["job_id"]) == (202, first.json()["job_id"])
    again = await _ingest(app, {**body, "filename": "order copy.pdf"})
    assert (again.status_code, again.json()["code"]) == (409, "collection_duplicate")


async def test_an_upload_date_collection_gives_the_job_todays_date() -> None:
    app, jobs, _, body = await _setup(
        CollectionSettings(effective_from_rule="upload"), FakeStoredObject(MIB, PDF, SHA)
    )
    response = await _ingest(app, {**body, "filename": "order.pdf"}, key="upload-day-1")
    assert response.status_code == 202, response.text
    job = await jobs.find_by_key("upload-day-1")
    assert job is not None
    assert job.effective_from is not None
    today = datetime.now(UTC).date()
    assert abs((job.effective_from - today).days) <= 1  # India's day, around UTC's


async def test_a_per_file_collection_takes_the_date_the_request_gives() -> None:
    app, jobs, _, body = await _setup(
        CollectionSettings(effective_from_rule="per_file"), FakeStoredObject(MIB, PDF, SHA)
    )
    sent = {**body, "filename": "order.pdf", "effective_from": "2026-04-01"}
    response = await _ingest(app, sent, key="per-file-key")
    assert response.status_code == 202, response.text
    job = await jobs.find_by_key("per-file-key")
    assert job is not None
    assert job.effective_from == date(2026, 4, 1)


async def test_an_unknown_object_is_left_to_the_job_store() -> None:
    store = _store()
    collection_id = await _collection(store, CollectionSettings(include_extensions=("pdf",)))
    app, _ = _app(store)
    body = {"collection_id": str(collection_id), "object_ref": "not-an-id", "filename": "a.docx"}
    response = await _ingest(app, body)
    # The fake job store takes any reference; what matters is that no collection rule ran.
    assert response.status_code == 202, response.text
