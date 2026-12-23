"""POST /api/v1/uploads on fakes: a chat attachment goes to Vault's object store, in quarantine,
masked and typed from its bytes (CH-04, ADR 0014). The Postgres + SeaweedFS path is covered by
tests/integration/test_s3_object_store.py; this pins the route's checks."""

from __future__ import annotations

import dataclasses
import io
import zipfile
from typing import Any
from uuid import UUID

import httpx
import pytest
import yaml

from tests.unit.test_api_chat import ORG, services
from tests.unit.test_api_chats import REPO
from utinix.api import uploads
from utinix.api.app import create_app
from utinix.api.wiring import ChatServices
from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeObjectStore
from utinix.vault.ports import ObjectStore

PDF = b"%PDF-1.7\n1 0 obj << >> endobj\n%%EOF\n"


async def with_store(store: FakeObjectStore) -> ChatServices:
    def for_org(org_id: UUID) -> ObjectStore:
        assert org_id == ORG, "the caller's organisation, from the session (I-2)"
        return store

    return dataclasses.replace(await services(), objects=for_org)


async def upload(
    chat: ChatServices | None,
    data: bytes,
    filename: str = "policy.pdf",
    *,
    field: str = "file",
) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/api/v1/uploads", files={field: (filename, data)})


async def test_a_pdf_is_stored_in_quarantine_as_one_persons_file() -> None:
    store = FakeObjectStore()
    response = await upload(await with_store(store), PDF)
    assert response.status_code == 201
    body = response.json()
    assert (body["name"], body["size"], body["kind"]) == ("policy.pdf", len(PDF), "PDF")
    file_id = UUID(body["fileId"])
    assert store.objects[file_id] == PDF
    assert store.status[file_id] == "pending", "nothing is downloadable before the scan"
    assert store.privacy[file_id] == "PER"


async def test_the_type_comes_from_the_bytes_not_the_name() -> None:
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, "w") as archive:
        archive.writestr("word/document.xml", "<w:document/>")
    store = FakeObjectStore()
    chat = await with_store(store)
    assert (await upload(chat, docx.getvalue(), "notes.bin")).json()["kind"] == "DOCX"
    assert (await upload(chat, PDF, "renamed.txt")).json()["kind"] == "PDF"
    refused = await upload(chat, b"MZ\x90\x00\x03\x00\x00\x00", "invoice.pdf.exe")
    assert refused.status_code == 415
    assert refused.json()["code"] == "unsupported_type"


async def test_the_file_name_is_masked_before_it_is_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeObjectStore()
    seen: list[MaskedText | None] = []
    real_put = store.put

    async def recording(data: bytes, **kwargs: Any) -> UUID:
        seen.append(kwargs.get("display_name"))
        return await real_put(data, **kwargs)

    monkeypatch.setattr(store, "put", recording)
    response = await upload(await with_store(store), PDF, "C:\\fakepath\\bill 9876543210.pdf")
    name = response.json()["name"]
    assert "9876543210" not in name, "masked at ingress (I-6)"
    assert "fakepath" not in name
    assert seen == [MaskedText(name)]


async def test_too_large_empty_and_missing_files_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 1024)
    store = FakeObjectStore()
    chat = await with_store(store)
    assert (await upload(chat, PDF + b" " * 2048)).status_code == 413
    assert (await upload(chat, b"")).status_code == 400
    assert (await upload(chat, PDF, field="other")).status_code == 400
    assert store.objects == {}


async def test_a_store_outage_is_503_and_no_store_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FakeObjectStore()

    async def down(*args: object, **kwargs: object) -> UUID:
        raise ConnectionError("object store unavailable")

    monkeypatch.setattr(store, "put", down)
    outage = await upload(await with_store(store), PDF)
    assert (outage.status_code, outage.json()["code"]) == (503, "storage_unavailable")
    assert (await upload(await services(), PDF)).status_code == 503
    assert (await upload(None, PDF)).status_code == 503


def test_the_route_and_its_reply_are_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    operation = spec["paths"]["/api/v1/uploads"]["post"]
    assert operation["operationId"] == "uploadFile"
    required = set(spec["components"]["schemas"]["FileRef"]["required"])
    assert required == {"fileId", "name", "size", "kind"}
