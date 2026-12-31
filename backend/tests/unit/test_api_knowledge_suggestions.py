"""Files people send in for a collection, on Vault's fakes: send, list, open, decide.

The people here share one organisation: `ASHA` and `BINA` are knowledge owners, `CHAND` is an
ordinary employee. All can open the collection; `ELSEWHERE` cannot (I-5).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from utinix.api.app import create_app
from utinix.api.knowledge_uploads import form_file, take_reason
from utinix.keystone import Principal
from utinix.vault.fakes import (
    FakeCollectionAdmin,
    FakeKnowledgeReader,
    FakeKnowledgeSuggestions,
    FakeObjectStore,
)
from utinix.vault.ports import (
    SUGGESTIONS_WAITING_MAX,
    Caller,
    CollectionIntake,
    CollectionSettings,
    ReadableCollection,
)
from utinix_server.main import knowledge_suggestions_from_env

ORG = uuid.uuid4()
NOTE = b"Tariff schedule for domestic consumers of the licensee, effective this year."
OWNER = frozenset({"knowledge_owner"})


def _person(*groups: str, roles: frozenset[str] = frozenset()) -> Principal:
    return Principal(user_id=str(uuid.uuid4()), org_id=ORG, groups=frozenset(groups), roles=roles)


ASHA = _person("tariffs", roles=OWNER)
BINA = _person("tariffs", roles=OWNER)
CHAND = _person("tariffs")
ELSEWHERE = _person("legal", roles=OWNER)


class _Rules(FakeCollectionAdmin):
    """Vault's collection store, reduced to one answer: what this file is judged on."""

    def __init__(self, settings: CollectionSettings) -> None:
        super().__init__(org_id=ORG)
        self.settings = settings

    async def intake(
        self, caller: Caller, collection_ref: str, object_id: uuid.UUID
    ) -> CollectionIntake | None:
        return CollectionIntake(
            collection_id=uuid.UUID(collection_ref),
            settings=self.settings,
            size_bytes=len(NOTE),
            media_type="text/plain",
            duplicate=False,
        )


async def _streamed(
    app: FastAPI, path: str, content: Any, headers: dict[str, str]
) -> tuple[int, bytes]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(path, content=content, headers=headers)
        return response.status_code, response.content


@dataclass
class World:
    rules: FakeCollectionAdmin | None = None
    objects: Any = field(default_factory=FakeObjectStore)
    reader: FakeKnowledgeReader = field(default_factory=lambda: FakeKnowledgeReader(org_id=ORG))

    def __post_init__(self) -> None:
        self.collection = ReadableCollection(
            id=uuid.uuid4(),
            name="Tariff orders",
            privacy_class="ORG",
            owner_user_id=uuid.UUID(ASHA.user_id),
            owner_name="Asha Rao",
            documents=0,
            updated_at=datetime(2026, 12, 1, 9, 30, tzinfo=UTC),
        )
        self.reader.add_collection(self.collection, frozenset({"tariffs"}))
        self.suggestions = FakeKnowledgeSuggestions(
            self.reader, names={uuid.UUID(CHAND.user_id): "Chand Das"}
        )
        self.path = f"/api/v1/knowledge/{self.collection.id}"

    def app(self, who: Principal | None) -> FastAPI:
        app = create_app(
            knowledge=self.reader,
            knowledge_suggestions=self.suggestions,
            collections=self.rules,
            stores_for=lambda caller: self.objects,
        )
        app.state.dev_principal = who
        return app

    async def call(
        self, who: Principal | None, method: str, path: str = "", **kwargs: Any
    ) -> httpx.Response:
        transport = httpx.ASGITransport(app=self.app(who))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, self.path + path, **kwargs)

    async def send(
        self,
        who: Principal | None = CHAND,
        name: str = "tariff.txt",
        reason: str | None = None,
        data: bytes = NOTE,
    ) -> httpx.Response:
        form = {} if reason is None else {"data": {"reason": reason}}
        files = {"file": (name, data, "application/octet-stream")}
        return await self.call(who, "POST", "/docs:suggest", files=files, **form)

    async def decide(self, who: Principal | None, sent: str, decision: str) -> httpx.Response:
        return await self.call(who, "POST", f"/review/{sent}", json={"decision": decision})

    async def detail(self, who: Principal) -> dict[str, Any]:
        response = await self.call(who, "GET")
        assert response.status_code == 200
        return response.json()


async def test_an_employee_sends_a_file_and_it_only_waits() -> None:
    world = World()
    response = await world.send(reason="Agents keep asking")
    assert response.status_code == 202
    sent = response.json()
    uuid.UUID(sent.pop("id"))
    assert sent == {
        "name": "tariff.txt",
        "type": "TXT",
        "status": "review",
        "reason": "Agents keep asking",
    }
    assert list(world.objects.objects.values()) == [NOTE]
    assert world.suggestions.queued == []  # nothing for Lens to read yet


async def test_the_sender_sees_it_waiting_and_an_owner_is_asked_to_decide() -> None:
    world = World()
    sent = (await world.send(reason="Agents keep asking")).json()["id"]

    mine = await world.detail(CHAND)
    assert (mine["mySuggestions"], mine["canReview"]) == (["tariff.txt"], False)
    assert (mine["reviewCount"], mine["review"], mine["docs"]) == (0, [], [])

    asked = await world.detail(ASHA)
    assert (asked["mySuggestions"], asked["canReview"], asked["reviewCount"]) == ([], True, 1)
    [item] = asked["review"]
    assert (item["id"], item["name"], item["status"]) == (sent, "tariff.txt", "review")
    assert item["by"] == {"id": CHAND.user_id, "name": "Chand Das"}
    assert (item["reason"], item["replaces"]) == ("Agents keep asking", False)


async def test_the_collection_list_counts_what_waits() -> None:
    world = World()
    await world.send()
    transport = httpx.ASGITransport(app=world.app(ASHA))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        [row] = (await client.get("/api/v1/knowledge")).json()["items"]
    assert (row["reviewCount"], row["canReview"]) == (1, True)


async def test_an_owner_approves_and_lens_is_given_the_file() -> None:
    world = World()
    sent = (await world.send()).json()["id"]
    response = await world.decide(ASHA, sent, "approve")
    assert (response.status_code, response.json()) == (200, {"outcome": "approved"})
    [(queued, start)] = world.suggestions.queued
    assert start is None  # this collection sets no date
    assert queued.file_name.value == "tariff.txt"
    assert (await world.detail(CHAND))["mySuggestions"] == []


async def test_a_refused_file_is_told_to_its_sender_only() -> None:
    world = World()
    sent = (await world.send()).json()["id"]
    response = await world.decide(ASHA, sent, "reject")
    assert (response.status_code, response.json()) == (200, {"outcome": "rejected"})
    assert world.suggestions.queued == []
    mine = await world.detail(CHAND)
    assert [(d["name"], d["status"]) for d in mine["docs"]] == [("tariff.txt", "rejected")]
    assert (mine["mySuggestions"], (await world.detail(ASHA))["docs"]) == ([], [])


async def test_nobody_decides_on_their_own_file() -> None:
    world = World()
    sent = (await world.send(ASHA)).json()["id"]
    assert (await world.detail(ASHA))["review"] == []
    response = await world.decide(ASHA, sent, "approve")
    assert (response.status_code, response.json()["code"]) == (409, "self_approval")
    assert (await world.decide(BINA, sent, "approve")).status_code == 200


async def test_a_decision_is_final() -> None:
    world = World()
    sent = (await world.send()).json()["id"]
    await world.decide(ASHA, sent, "reject")
    response = await world.decide(BINA, sent, "approve")
    assert (response.status_code, response.json()["code"]) == (409, "already_decided")
    assert world.suggestions.queued == []


async def test_only_an_owner_who_can_open_the_collection_decides() -> None:
    world = World()
    sent = (await world.send()).json()["id"]
    assert (await world.decide(None, sent, "approve")).status_code == 401
    assert (await world.decide(CHAND, sent, "approve")).status_code == 403
    assert (await world.decide(ELSEWHERE, sent, "approve")).status_code == 404
    assert (await world.decide(ASHA, str(uuid.uuid4()), "approve")).status_code == 404
    assert (await world.decide(ASHA, "not-an-id", "approve")).status_code == 404
    assert (await world.decide(ASHA, sent, "maybe")).status_code == 422
    assert world.suggestions.queued == []


@pytest.mark.parametrize(("who", "status"), [(None, 401), (ELSEWHERE, 404)])
async def test_a_file_for_a_collection_one_cannot_open_is_never_stored(
    who: Principal | None, status: int
) -> None:
    world = World()
    assert (await world.send(who)).status_code == status
    assert not world.objects.objects


async def test_a_file_the_gate_refuses_is_not_stored_or_sent_in() -> None:
    world = World()
    response = await world.send(name="a.exe", data=b"MZ\x90\x00" + b"\x00" * 100)
    assert (response.status_code, response.json()["code"]) == (415, "type_not_allowed")
    assert not world.objects.objects
    assert not world.suggestions.rows


async def test_one_person_can_only_have_so_many_files_waiting() -> None:
    world = World()
    for number in range(SUGGESTIONS_WAITING_MAX):
        assert (await world.send(data=NOTE + str(number).encode())).status_code == 202
    response = await world.send(data=NOTE + b"more")
    assert (response.status_code, response.json()["code"]) == (429, "too_many_waiting")


async def test_a_file_past_the_limit_is_refused_before_it_is_stored() -> None:
    world = World()
    for number in range(SUGGESTIONS_WAITING_MAX):
        await world.send(data=NOTE + str(number).encode())
    await world.send(data=NOTE + b"one more")
    assert len(world.objects.objects) == SUGGESTIONS_WAITING_MAX


async def test_one_person_sends_one_file_at_a_time() -> None:
    world, arrived, go_on = World(), asyncio.Event(), asyncio.Event()
    app = world.app(CHAND)

    async def slow_body() -> AsyncIterator[bytes]:
        yield b"--b\r\n"
        arrived.set()
        await go_on.wait()
        yield (_part("file", NOTE, "a.txt") + b"--b--\r\n").removeprefix(b"--b\r\n")

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    path = f"{world.path}/docs:suggest"
    first = asyncio.create_task(_streamed(app, path, slow_body(), headers))
    await arrived.wait()
    second = await _streamed(app, path, _part("file", NOTE, "b.txt") + b"--b--\r\n", headers)
    assert (second[0], b"upload_in_progress" in second[1]) == (429, True)
    go_on.set()
    assert (await first)[0] == 202
    third = await _streamed(app, path, _part("file", NOTE, "b.txt") + b"--b--\r\n", headers)
    assert third[0] == 202  # the slot is free again


async def test_bytes_the_scanner_blocked_are_not_taken_or_approved() -> None:
    world = World()
    sent = (await world.send()).json()["id"]
    world.suggestions.blocked.update(world.objects.objects)
    approved = await world.decide(ASHA, sent, "approve")
    assert (approved.status_code, approved.json()["code"]) == (409, "file_blocked")
    assert world.suggestions.queued == []
    assert (await world.decide(ASHA, sent, "reject")).status_code == 200


async def test_the_same_blocked_bytes_sent_again_say_so() -> None:
    world = World()
    await world.send()
    world.suggestions.blocked.update(world.objects.objects)
    response = await world.send()
    assert (response.status_code, response.json()["code"]) == (403, "file_blocked")


async def test_a_reason_loses_control_characters_and_keeps_joiners() -> None:
    world = World()
    response = await world.send(reason="क्\u200dष\x00 sent\x07 twice")
    assert (response.status_code, response.json()["reason"]) == (202, "क्\u200dष sent twice")


async def test_an_owner_is_told_when_two_waiting_files_share_a_name() -> None:
    world = World()
    await world.send()
    assert [d["replaces"] for d in (await world.detail(ASHA))["review"]] == [False]
    second = (await world.send(BINA, data=NOTE + b" Revised.")).json()["id"]
    [first, _] = (await world.detail(_person("tariffs", roles=OWNER)))["review"]
    assert first["replaces"]
    await world.decide(ASHA, first["id"], "approve")
    [left] = (await world.detail(ASHA))["review"]
    assert (left["id"], left["replaces"]) == (second, True)


@pytest.mark.parametrize(
    ("settings", "status", "code"),
    [
        (CollectionSettings(include_extensions=("pdf",)), 415, "collection_file_type"),
        (CollectionSettings(exclude_patterns=("tariff*",)), 422, "collection_file_excluded"),
        (CollectionSettings(effective_from_rule="per_file"), 422, "effective_date_required"),
    ],
)
async def test_an_approval_keeps_to_the_collections_own_rules(
    settings: CollectionSettings, status: int, code: str
) -> None:
    world = World()
    sent = (await world.send()).json()["id"]
    world.rules = _Rules(settings)
    response = await world.decide(ASHA, sent, "approve")
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert world.suggestions.queued == []
    assert (await world.detail(ASHA))["reviewCount"] == 1  # it still waits
    assert (await world.decide(CHAND, sent, "approve")).status_code == 403


async def test_a_collection_that_dates_files_by_upload_dates_an_approved_one() -> None:
    world = World()
    sent = (await world.send()).json()["id"]
    world.rules = _Rules(CollectionSettings(effective_from_rule="upload"))
    assert (await world.decide(ASHA, sent, "approve")).status_code == 200
    [(_, start)] = world.suggestions.queued
    assert start is not None


async def test_the_owner_and_the_sender_can_open_the_waiting_file() -> None:
    world = World()
    sent = (await world.send(name="tariff order.txt")).json()["id"]
    path = f"/review/{sent}/content"
    checking = await world.call(ASHA, "GET", path)
    assert (checking.status_code, checking.json()["code"]) == (409, "file_not_ready")

    [object_id] = world.objects.objects
    world.objects.status[object_id] = "clean"
    for who in (ASHA, CHAND):
        response = await world.call(who, "GET", path)
        assert (response.status_code, response.content) == (200, NOTE)
        assert response.headers["content-type"] == "application/octet-stream"
        disposition = response.headers["content-disposition"]
        assert disposition == "attachment; filename*=UTF-8''tariff%20order.txt"
        assert response.headers["x-content-type-options"] == "nosniff"
    for other in (_person("tariffs"), ELSEWHERE):
        assert (await world.call(other, "GET", path)).status_code == 404
    assert (await world.call(ASHA, "GET", f"/review/{uuid.uuid4()}/content")).status_code == 404

    world.objects.status[object_id] = "blocked"
    blocked = await world.call(ASHA, "GET", path)
    assert (blocked.status_code, blocked.json()["code"]) == (403, "file_blocked")


async def test_the_name_and_the_reason_are_masked_and_never_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    with caplog.at_level(logging.DEBUG):
        response = await world.send(name="call 9876543210.txt", reason="ask  9876543210\nplease")
        sent = response.json()
        await world.decide(ASHA, sent["id"], "approve")
    assert response.status_code == 202
    assert "9876543210" not in response.text
    assert sent["reason"].startswith("ask ")
    assert sent["reason"].endswith(" please")
    logged = " ".join(str(vars(record)) for record in caplog.records if "utinix" in record.name)
    assert "9876543210" not in logged
    assert "please" not in logged


@pytest.mark.parametrize("split", ["98765\n43210", "2345\r\n6789\r\n0124", "98765 \n 43210"])
async def test_a_number_split_over_lines_is_masked_before_it_is_joined(split: str) -> None:
    sent = (await World().send(reason=f"Asha\n{split} please")).json()
    assert " ".join(split.split()) not in sent["reason"]
    assert sent["reason"].startswith("Asha ")


async def test_the_same_file_sent_again_answers_with_what_is_kept() -> None:
    world = World()
    first = (await world.send(name="wrong.txt", reason="old")).json()
    again = (await world.send(name="tariff-2027.txt", reason="corrected")).json()
    assert again == first
    assert (again["name"], again["reason"]) == ("wrong.txt", "old")


async def test_without_a_database_every_operation_says_so() -> None:
    app = create_app()
    app.state.dev_principal = ASHA
    base = f"/api/v1/knowledge/{uuid.uuid4()}"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        answers = [
            await client.post(f"{base}/docs:suggest", files={"file": ("a.txt", NOTE)}),
            await client.post(f"{base}/review/{uuid.uuid4()}", json={"decision": "approve"}),
            await client.get(f"{base}/review/{uuid.uuid4()}/content"),
        ]
    for response in answers:
        assert (response.status_code, response.json()["code"]) == (503, "knowledge_unavailable")
    assert knowledge_suggestions_from_env({}) is None


class _Down:
    async def one(self, *_: object) -> Any:
        raise ConnectionError

    async def waiting(self, *_: object) -> Any:
        raise ConnectionError

    async def visible(self, *_: object) -> Any:
        raise ConnectionError

    async def decide(self, *_: object, **__: object) -> Any:
        raise ConnectionError

    async def suggest(self, *_: object) -> Any:
        raise ConnectionError


async def test_a_database_that_is_down_is_a_503() -> None:
    world = World()
    world.suggestions = _Down()  # type: ignore[assignment]  # stands in for a dead database
    wanted = str(uuid.uuid4())
    answers = [
        await world.send(),
        await world.decide(ASHA, wanted, "approve"),
        await world.call(ASHA, "GET", f"/review/{wanted}/content"),
        await world.call(ASHA, "GET"),
    ]
    for response in answers:
        assert (response.status_code, response.json()["code"]) == (503, "knowledge_unavailable")


def _part(name: str, content: bytes, filename: str | None = None) -> bytes:
    named = "" if filename is None else f'; filename="{filename}"'
    head = f'--b\r\nContent-Disposition: form-data; name="{name}"{named}\r\n\r\n'
    return head.encode() + content + b"\r\n"


def test_a_reason_is_taken_off_the_form_and_the_file_is_left() -> None:
    body = bytearray(_part("reason", "ଶୁଳ୍କ".encode()) + _part("file", NOTE, "a.txt") + b"--b--\r\n")
    assert take_reason(body, b"b") == "ଶୁଳ୍କ"
    assert form_file(body, b"b") == ("a.txt", NOTE)


@pytest.mark.parametrize(
    "first",
    [
        _part("file", NOTE, "a.txt"),
        _part("reason", NOTE, "hidden.txt"),
        _part("other", b"x"),
        _part("reason", b"x" * 20_000),
    ],
)
def test_only_a_short_plain_leading_reason_is_taken(first: bytes) -> None:
    body = bytearray(first + _part("file", NOTE, "b.txt") + b"--b--\r\n")
    before = bytes(body)
    assert take_reason(body, b"b") is None
    assert (bytes(body), form_file(body, b"b")) == (before, None)


async def test_the_console_upload_still_refuses_a_second_field() -> None:
    world = World()
    transport = httpx.ASGITransport(app=world.app(ASHA))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/admin/v1/uploads", files={"file": ("a.txt", NOTE)}, data={"reason": "x"}
        )
    assert (response.status_code, response.json()["code"]) == (400, "invalid_form")
