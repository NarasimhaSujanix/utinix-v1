"""The chat app's knowledge reads on Vault's fake: list, one collection and its documents.

The caller comes from the dev principal (I-2); the fake applies the policies' rule: a
collection is readable when its audience overlaps the session's groups (I-5).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from utinix.api.app import create_app
from utinix.keystone import Principal
from utinix.vault.fakes import FakeKnowledgeReader
from utinix.vault.ports import (
    KNOWLEDGE_DOCUMENTS_MAX,
    Caller,
    PublishedDocument,
    PublishedReading,
    ReadableCollection,
)
from utinix_server import main as server_main
from utinix_server.main import knowledge_reader_from_env

LIST = "/api/v1/knowledge"
ORG = uuid.uuid4()
USER = uuid.uuid4()
OWNER = uuid.uuid4()
T0 = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
NAME = "Tariff orders of the commission"
TITLE = "Tariff order 2026-27"


def _who(*groups: str, roles: frozenset[str] = frozenset(), org_id: uuid.UUID = ORG) -> Principal:
    return Principal(user_id=str(USER), org_id=org_id, groups=frozenset(groups), roles=roles)


def _collection(
    name: str = NAME, owner: uuid.UUID | None = OWNER, **over: Any
) -> ReadableCollection:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": name,
        "privacy_class": "ORG",
        "owner_user_id": owner,
        "owner_name": "Asha Rao" if owner is not None else "",
        "documents": 0,
        "updated_at": T0,
    }
    fields.update(over)
    return ReadableCollection(**fields)


def _document(
    title: str = TITLE,
    *,
    at: datetime = T0,
    pages: int | None = 12,
    reading: PublishedReading | None = None,
) -> PublishedDocument:
    return PublishedDocument(
        id=uuid.uuid4(),
        title=title,
        version_no=2,
        effective_from=at - timedelta(days=1),
        page_count=pages,
        published_at=at,
        reading=reading,
    )


async def _detail(*documents: PublishedDocument) -> dict[str, Any]:
    """One collection holding `documents`, as a member of its audience reads it."""
    tariff = _collection()
    store = _store((tariff, frozenset({"billing"})))
    for document in documents:
        store.add_document(tariff.id, document)
    response = await _get(_app(_who("billing"), store), f"{LIST}/{tariff.id}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _store(*collections: tuple[ReadableCollection, frozenset[str]]) -> FakeKnowledgeReader:
    store = FakeKnowledgeReader(org_id=ORG)
    for collection, audience in collections:
        store.add_collection(collection, audience)
    return store


def _app(who: Principal | None, store: Any) -> FastAPI:
    app = create_app(knowledge=store)
    app.state.dev_principal = who
    return app


async def _get(app: FastAPI, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path, **kwargs)


# --------------------------------------------------------------------------- what a reader sees


async def test_a_member_of_an_audience_group_sees_the_collection_with_neutral_extras() -> None:
    tariff = _collection(documents=0)
    store = _store((tariff, frozenset({"billing"})))
    store.add_document(tariff.id, _document(at=T0 + timedelta(days=3)))

    response = await _get(_app(_who("billing", "all-staff"), store), LIST)

    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert item == {
        "id": str(tariff.id),
        "name": NAME,
        "owner": {"id": str(OWNER), "name": "Asha Rao"},
        "editors": [],
        "sensitivity": "internal",
        "noAccess": False,
        "count": 1,
        "updatedAt": "2026-12-04T09:30:00Z",
        "role": "reader",
        "sources": [],
        "usedBy": [],
        "reviewCount": 0,
        "canReview": False,
        "mySuggestions": [],
        "quality": [],
    }


async def test_the_owner_is_told_so_and_an_unknown_owner_is_left_out() -> None:
    mine = _collection("Mine", owner=USER)
    orphan = _collection("Orphan", owner=None)
    store = _store((mine, frozenset({"billing"})), (orphan, frozenset({"billing"})))

    items = (await _get(_app(_who("billing"), store), LIST)).json()["items"]

    assert [(i["name"], i["role"]) for i in items] == [("Mine", "owner"), ("Orphan", "reader")]
    assert "owner" not in items[1]


async def test_the_list_is_sorted_by_name_in_any_case() -> None:
    store = _store(
        (_collection("zonal circulars"), frozenset({"billing"})),
        (_collection("Accounts manual"), frozenset({"billing"})),
        (_collection("HR rules"), frozenset({"billing"})),
    )
    items = (await _get(_app(_who("billing"), store), LIST)).json()["items"]
    assert [i["name"] for i in items] == ["Accounts manual", "HR rules", "zonal circulars"]


@pytest.mark.parametrize(
    ("privacy", "word"),
    [("PUB", "internal"), ("ORG", "internal"), ("RST", "restricted"), ("PER", "restricted")],
)
async def test_privacy_classes_map_to_the_two_words_the_app_knows(privacy: str, word: str) -> None:
    store = _store((_collection(privacy_class=privacy), frozenset({"billing"})))
    [item] = (await _get(_app(_who("billing"), store), LIST)).json()["items"]
    assert item["sensitivity"] == word


# --------------------------------------------------------------------------- who sees nothing (I-5)


@pytest.mark.parametrize(
    "who",
    [
        _who("hr"),  # no overlap
        _who(),  # no groups at all
        _who(roles=frozenset({"platform_admin", "knowledge_owner"})),  # roles give no reach
        _who("billing", org_id=uuid.uuid4()),  # another organisation
    ],
)
async def test_a_caller_outside_the_audience_sees_nothing_and_gets_404(who: Principal) -> None:
    tariff = _collection()
    store = _store((tariff, frozenset({"billing"})))
    store.add_document(tariff.id, _document())
    app = _app(who, store)

    listed = await _get(app, LIST)
    detail = await _get(app, f"{LIST}/{tariff.id}")
    docs = await _get(app, f"{LIST}/{tariff.id}/docs")
    unknown = await _get(app, f"{LIST}/{uuid.uuid4()}")

    assert listed.json() == {"items": []}
    for refused in (detail, docs, unknown):
        assert refused.status_code == 404
        assert refused.json()["code"] == "not_found"
    # Unknown and not readable are the same answer, so the caller learns nothing.
    assert detail.json() == unknown.json()


async def test_an_archived_collection_is_not_listed() -> None:
    store = FakeKnowledgeReader(org_id=ORG)
    archived = _collection()
    store.add_collection(archived, frozenset({"billing"}), active=False)
    app = _app(_who("billing"), store)
    assert (await _get(app, LIST)).json() == {"items": []}
    assert (await _get(app, f"{LIST}/{archived.id}")).status_code == 404


async def test_groups_come_from_the_session_not_the_request() -> None:
    store = _store((_collection(), frozenset({"billing"})))
    response = await _get(
        _app(_who("hr"), store),
        LIST,
        params={"groups": "billing", "group": "billing"},
        headers={"X-Groups": "billing", "X-User-Groups": "billing"},
    )
    assert response.json() == {"items": []}


# --------------------------------------------------------------------------- documents


async def test_one_collection_carries_its_published_documents_newest_first() -> None:
    tariff = _collection()
    store = _store((tariff, frozenset({"billing"})))
    old = _document("Supply code", at=T0, pages=None)
    new = _document(TITLE, at=T0 + timedelta(days=5))
    store.add_document(tariff.id, old)
    store.add_document(tariff.id, new)
    app = _app(_who("billing"), store)

    detail = await _get(app, f"{LIST}/{tariff.id}")
    docs = await _get(app, f"{LIST}/{tariff.id}/docs")

    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert (body["count"], body["review"]) == (2, [])
    assert body["docs"] == docs.json()["items"]
    assert body["docs"] == [
        {
            "id": str(new.id),
            "name": TITLE,
            "status": "live",
            "effectiveAt": "2026-12-05T09:30:00Z",
            "updatedAt": "2026-12-06T09:30:00Z",
            "pages": 12,
        },
        {
            "id": str(old.id),
            "name": "Supply code",
            "status": "live",
            "effectiveAt": "2026-11-30T09:30:00Z",
            "updatedAt": "2026-12-01T09:30:00Z",
        },
    ]


# --------------------------------------------------------------------------- Read Quality


async def test_a_document_says_how_much_of_it_was_read_cleanly_rounded_down() -> None:
    body = await _detail(_document(reading=PublishedReading(7, 6, 0, 0, to_check=0)))
    [doc] = body["docs"]
    assert doc["quality"] == 85  # 6 of 7 is 85.7: never rounded up to a better reading
    assert "toCheck" not in doc


async def test_a_document_says_how_many_places_nobody_has_accepted_yet() -> None:
    body = await _detail(_document(reading=PublishedReading(4, 2, 2, 1, to_check=3)))
    [doc] = body["docs"]
    assert (doc["quality"], doc["toCheck"]) == (50, 3)


async def test_a_document_without_a_reading_says_nothing_about_quality() -> None:
    body = await _detail(_document())
    [doc] = body["docs"]
    assert "quality" not in doc
    assert "toCheck" not in doc
    assert body["quality"] == []


async def test_a_collection_adds_up_the_readings_of_its_documents() -> None:
    body = await _detail(
        _document("A", reading=PublishedReading(10, 10, 3, 3, to_check=0)),
        _document("B", reading=PublishedReading(30, 15, 1, 0, to_check=2)),
        _document("C"),  # no reading: counts for nothing
    )
    assert body["quality"] == [62, 75]  # 25 of 40 parts, 3 of 4 tables


async def test_a_collection_without_tables_gives_no_table_share() -> None:
    body = await _detail(_document(reading=PublishedReading(8, 8, 0, 0, to_check=0)))
    assert body["quality"] == [100]


async def test_the_document_list_carries_the_same_quality() -> None:
    tariff = _collection()
    store = _store((tariff, frozenset({"billing"})))
    store.add_document(tariff.id, _document(reading=PublishedReading(4, 3, 0, 0, to_check=1)))
    response = await _get(_app(_who("billing"), store), f"{LIST}/{tariff.id}/docs")
    [doc] = response.json()["items"]
    assert (doc["quality"], doc["toCheck"]) == (75, 1)


async def test_the_list_of_collections_gives_no_quality() -> None:
    tariff = _collection()
    store = _store((tariff, frozenset({"billing"})))
    store.add_document(tariff.id, _document(reading=PublishedReading(4, 4, 0, 0, to_check=0)))
    [item] = (await _get(_app(_who("billing"), store), LIST)).json()["items"]
    assert item["quality"] == []


async def test_an_empty_collection_answers_an_empty_list() -> None:
    tariff = _collection()
    app = _app(_who("billing"), _store((tariff, frozenset({"billing"}))))
    assert (await _get(app, f"{LIST}/{tariff.id}/docs")).json() == {"items": []}
    assert (await _get(app, f"{LIST}/{tariff.id}")).json()["docs"] == []


async def test_the_fake_caps_the_document_list() -> None:
    tariff = _collection()
    store = _store((tariff, frozenset({"billing"})))
    for n in range(KNOWLEDGE_DOCUMENTS_MAX + 3):
        store.add_document(tariff.id, _document(f"Doc {n}", at=T0 + timedelta(minutes=n)))
    found = await store.documents(Caller(ORG, USER, groups=frozenset({"billing"})), tariff.id)
    assert found is not None
    assert len(found) == KNOWLEDGE_DOCUMENTS_MAX
    assert found[0].title == f"Doc {KNOWLEDGE_DOCUMENTS_MAX + 2}"


# --------------------------------------------------------------------------- refusals


async def test_a_malformed_id_is_404_without_asking_vault() -> None:
    class Exploding(FakeKnowledgeReader):
        async def collection(self, caller: Caller, collection_id: uuid.UUID) -> None:
            raise AssertionError("not called")

    app = _app(_who("billing"), Exploding(org_id=ORG))
    for path in (f"{LIST}/not-a-uuid", f"{LIST}/not-a-uuid/docs"):
        assert (await _get(app, path)).status_code == 404


async def test_without_a_session_every_route_answers_401() -> None:
    tariff = _collection()
    app = _app(None, _store((tariff, frozenset({"billing"}))))
    for path in (LIST, f"{LIST}/{tariff.id}", f"{LIST}/{tariff.id}/docs"):
        response = await _get(app, path)
        assert response.status_code == 401
        assert response.json()["code"] == "unauthenticated"


async def test_without_a_database_every_route_answers_503() -> None:
    app = _app(_who("billing"), None)
    some = uuid.uuid4()
    for path in (LIST, f"{LIST}/{some}", f"{LIST}/{some}/docs"):
        response = await _get(app, path)
        assert response.status_code == 503
        assert response.json()["code"] == "knowledge_unavailable"


class _Down(FakeKnowledgeReader):
    async def collections(self, caller: Caller) -> list[ReadableCollection]:
        raise ConnectionError("down")

    async def collection(self, caller: Caller, collection_id: uuid.UUID) -> None:
        raise ConnectionError("down")

    async def documents(self, caller: Caller, collection_id: uuid.UUID) -> None:
        raise ConnectionError("down")


async def test_an_outage_answers_503_and_logs_no_names(caplog: pytest.LogCaptureFixture) -> None:
    app = _app(_who("billing"), _Down(org_id=ORG))
    some = uuid.uuid4()
    with caplog.at_level(logging.DEBUG):
        for path in (LIST, f"{LIST}/{some}", f"{LIST}/{some}/docs"):
            response = await _get(app, path)
            assert response.status_code == 503
    assert {r.getMessage() for r in caplog.records if r.name == "utinix.api.knowledge"} == {
        "api.knowledge.unavailable"
    }


async def test_reads_log_no_collection_names_or_titles(caplog: pytest.LogCaptureFixture) -> None:
    tariff = _collection()
    store = _store((tariff, frozenset({"billing"})))
    store.add_document(tariff.id, _document())
    app = _app(_who("billing"), store)
    with caplog.at_level(logging.DEBUG):
        for path in (LIST, f"{LIST}/{tariff.id}", f"{LIST}/{tariff.id}/docs"):
            assert (await _get(app, path)).status_code == 200
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    for secret in (NAME, TITLE, "Asha Rao"):
        assert secret not in logged


def test_without_a_database_url_there_is_no_reader() -> None:
    assert knowledge_reader_from_env({}) is None


def test_the_api_builds_its_reader_from_the_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    reader = object()

    def fake_engine(url: str) -> str:
        opened.append(url)
        return "engine"

    def fake_reader(engine: object) -> object:
        assert engine == "engine"
        return reader

    monkeypatch.setattr(server_main.vault, "create_engine", fake_engine)
    monkeypatch.setattr(server_main.vault, "create_knowledge_reader", fake_reader)
    assert knowledge_reader_from_env({"UTINIX_DATABASE_URL": "postgresql+psycopg://x/y"}) is reader
    assert opened == ["postgresql+psycopg://x/y"]
