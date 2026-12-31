"""POST /admin/v1/uploads: a knowledge file from the console into quarantine, checked first."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from utinix.api import knowledge_uploads
from utinix.api.app import create_app
from utinix.api.knowledge_uploads import form_file
from utinix.keystone import Principal
from utinix.vault.fakes import FakeObjectStore

PATH = "/admin/v1/uploads"
NOTE = b"Tariff schedule for domestic consumers of the licensee, effective this year."
STAFF = uuid.uuid4()


def _who(*roles: str, user_id: str = str(STAFF)) -> Principal:
    return Principal(
        user_id=user_id, org_id=uuid.uuid4(), groups=frozenset(), roles=frozenset(roles)
    )


def _app(who: Principal | None, store: Any) -> FastAPI:
    app = create_app(stores_for=None if store is None else lambda caller: store)
    app.state.dev_principal = who
    return app


async def _post(app: FastAPI, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(PATH, **kwargs)


def _file(data: bytes = NOTE, name: str = "tariff.txt") -> dict[str, Any]:
    return {"files": {"file": (name, data, "application/octet-stream")}}


@pytest.mark.parametrize("role", ["knowledge_owner", "platform_admin"])
async def test_a_file_is_stored_in_quarantine_and_its_ref_returned(role: str) -> None:
    store = FakeObjectStore()
    response = await _post(_app(_who(role), store), **_file())
    assert response.status_code == 201
    body = response.json()
    object_id = uuid.UUID(body.pop("object_ref"))
    assert body == {"name": "tariff.txt", "media_type": "text/plain", "size_bytes": len(NOTE)}
    assert store.objects[object_id] == NOTE
    assert store.privacy[object_id] == "ORG"
    assert store.status[object_id] == "pending"
    assert store.uploader[object_id] == STAFF


async def test_a_file_sent_without_a_name_is_judged_by_its_bytes() -> None:
    store = FakeObjectStore()
    body = b'--b\r\nContent-Disposition: form-data; name="file"\r\n\r\n' + NOTE + b"\r\n--b--\r\n"
    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    response = await _post(_app(_who("knowledge_owner"), store), content=body, headers=headers)
    assert response.status_code == 201
    assert (response.json()["name"], response.json()["media_type"]) == ("file", "text/plain")


async def test_the_dev_principals_name_becomes_a_stable_id() -> None:
    store = FakeObjectStore()
    await _post(_app(_who("knowledge_owner", user_id="dev"), store), **_file())
    assert isinstance(next(iter(store.uploader.values())), uuid.UUID)


@pytest.mark.parametrize(
    ("who", "status"), [(None, 401), (_who(), 403), (_who("auditor"), 403), (_who("employee"), 403)]
)
async def test_only_knowledge_writers_may_upload(who: Principal | None, status: int) -> None:
    store = FakeObjectStore()
    assert (await _post(_app(who, store), **_file())).status_code == status
    assert not store.objects


async def test_without_a_store_the_route_says_so() -> None:
    response = await _post(_app(_who("knowledge_owner"), None), **_file())
    assert (response.status_code, response.json()["code"]) == (503, "storage_unavailable")


class _DownStore:
    async def put(self, data: bytes, **metadata: object) -> uuid.UUID:
        raise ConnectionError


async def test_a_store_that_is_down_is_a_503() -> None:
    response = await _post(_app(_who("knowledge_owner"), _DownStore()), **_file())
    assert (response.status_code, response.json()["code"]) == (503, "storage_unavailable")


@pytest.mark.parametrize(
    ("data", "name", "status", "code"),
    [
        (b"MZ\x90\x00" + b"\x00" * 100, "a.exe", 415, "type_not_allowed"),
        (NOTE, "tariff.pdf", 415, "type_mismatch"),
        (b"%PDF-1.7\n1 0 obj\n<</S/JavaScript/JS(a)>>\nendobj", "a.pdf", 422, "macros_present"),
        (b"\x1f\x8b" + b"\x00" * 100, "a.txt", 422, "archive_not_supported"),
        (b"", "a.txt", 422, "empty_document"),
    ],
)
async def test_a_file_the_gate_refuses_is_never_stored(
    data: bytes, name: str, status: int, code: str
) -> None:
    store = FakeObjectStore()
    response = await _post(_app(_who("knowledge_owner"), store), **_file(data, name))
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert response.headers["content-type"] == "application/problem+json"
    assert not store.objects


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("safety-ppe-policy@1.pdf", "safety-ppe-policy@1.pdf"),
        ("tariff-order@2.10.PDF", "tariff-order@2.10.PDF"),
        ("priya@utility.example.pdf", "[EMAIL]"),
        ("priya@utility.example", "[EMAIL]"),
        ("ramesh@okbank.pdf", "[EMAIL]"),
        ("priya@utility.example policy@1.pdf", "[EMAIL] policy@1.pdf"),
    ],
)
def test_a_version_after_an_at_sign_is_not_an_email(name: str, shown: str) -> None:
    assert knowledge_uploads.masked_name(name).value == shown


def test_a_number_after_an_at_sign_is_still_masked() -> None:
    assert "9876543210" not in knowledge_uploads.masked_name("bill@9876543210.pdf").value


async def test_a_name_is_masked_for_display_and_never_logged_or_echoed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = FakeObjectStore()
    app = _app(_who("knowledge_owner"), store)
    with caplog.at_level(logging.DEBUG):
        stored = await _post(app, **_file(name="aadhaar 2234 5678 9012.txt"))
        refused = await _post(app, **_file(name="aadhaar 2234 5678 9012.exe"))
    assert stored.status_code == 201
    assert refused.status_code == 415
    for text in (stored.text, refused.text, caplog.text):
        assert "2234" not in text  # Shield keeps the last four digits, as UIDAI allows


async def test_the_cap_stops_a_body_while_it_arrives(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(knowledge_uploads, "MAX_KNOWLEDGE_BYTES", 1000)
    monkeypatch.setattr(knowledge_uploads, "_FORM_OVERHEAD", 200)
    sent = 0

    async def pieces() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(100):
            sent += 1
            yield b"x" * 600

    app = _app(_who("knowledge_owner"), FakeObjectStore())
    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    for request in ({"content": pieces(), "headers": headers}, _file(b"a" * 5000)):
        response = await _post(app, **request)
        assert (response.status_code, response.json()["code"]) == (413, "too_large")


@pytest.mark.parametrize(
    "request_",
    [
        {"json": {"file": "x"}},
        {"content": b"x", "headers": {"Content-Type": "multipart/form-data"}},
        {"content": b"x", "headers": {"Content-Type": "multipart/form-data; boundary=b"}},
        {"files": {"other": ("a.txt", NOTE)}},
        {"files": [("file", ("a.txt", NOTE)), ("file", ("b.txt", NOTE))]},
        {"files": {"file": ("a.txt", NOTE)}, "data": {"user_id": "someone"}},
    ],
)
async def test_a_body_that_is_not_one_file_is_refused(request_: dict[str, Any]) -> None:
    store = FakeObjectStore()
    response = await _post(_app(_who("knowledge_owner"), store), **request_)
    assert (response.status_code, response.json()["code"]) == (400, "invalid_form")
    assert not store.objects


def _form(content: bytes, disposition: str = 'form-data; name="file"; filename="a"') -> bytes:
    return (
        f"--b\r\nContent-Disposition: {disposition}\r\n\r\n".encode() + content + b"\r\n--b--\r\n"
    )


@pytest.mark.parametrize("content", [b"", b"\r\n", b"--b", b"a\r\n\r\nb\x00\xff", b"\r\n--c"])
def test_the_bytes_come_out_as_they_went_in(content: bytes) -> None:
    assert form_file(_form(content), b"b") == ("a", content)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"preamble\r\n" + _form(b"x"),
        _form(b"x\r\n--b\r\n\r\ny"),
        _form(b"x")[:-6],
        _form(b"x") + b"more",
        _form(b"x", 'attachment; name="file"'),
        _form(b"x").replace(b"\r\n\r\n", b"\r\nContent-Transfer-Encoding: base64\r\n\r\n", 1),
        b"--b\r\nX: " + b"a" * 20_000 + b"\r\n\r\nx\r\n--b--",
    ],
)
def test_a_form_that_can_be_read_two_ways_is_refused(body: bytes) -> None:
    assert form_file(body, b"b") is None


@pytest.mark.parametrize(
    ("disposition", "name"),
    [
        ('form-data; name="file"', ""),
        ('form-data; name="file"; filename="\u0936.pdf"', "\u0936.pdf"),
        ("form-data; name=file; filename*=UTF-8''%E0%A4%B6.pdf", "\u0936.pdf"),
    ],
)
def test_the_filename_is_read_as_browsers_write_it(disposition: str, name: str) -> None:
    assert form_file(_form(b"x", disposition), b"b") == (name, b"x")
