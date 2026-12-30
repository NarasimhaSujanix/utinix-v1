"""With Utinix Files on, a file uploaded in the chat composer (POST /api/v1/uploads) is kept in
the uploader's own file space, so the chat's Files list shows it and they can remove it. Only
they see it (I-5); its name is masked at ingress (I-6)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
import pytest

from tests.unit.test_api_files import ORG, Client, person, uid
from utinix.api.uploads import numbered
from utinix.vault.api import scan_uploads
from utinix.vault.fakes import FakeFileSpace, FakeVirusScanner

PDF = b"%PDF-1.7\n1 0 obj << >> endobj\n%%EOF\n"


async def chat_upload(client: Client, name: str, data: bytes = PDF) -> httpx.Response:
    return await client.http.post("/api/v1/uploads", files={"file": (name, data)})


async def top_level(client: Client) -> list[dict[str, Any]]:
    listing = await client.json("GET", "/api/v1/files")
    assert listing.status_code == 200
    return listing.json()["items"]


async def test_a_chat_upload_shows_in_the_uploaders_files_and_can_be_removed() -> None:
    space = FakeFileSpace()
    alice = Client(space, person("alice"))
    made = await chat_upload(alice, "bill 9876543210.pdf")
    assert made.status_code == 201
    ref = made.json()
    assert "9876543210" not in ref["name"], "masked at ingress (I-6)"
    assert ref["kind"] == "PDF"

    [item] = await top_level(alice)
    assert (item["name"], item["size"], item["scan"]) == (ref["name"], len(PDF), "pending")
    assert item["reading"] is None
    entry = space.entries[UUID(item["id"])]
    assert entry.object_id == UUID(ref["fileId"]), "the chat refers to the stored bytes"
    assert entry.owner_id == uid("alice")

    await scan_uploads(space.objects, FakeVirusScanner())
    assert [i["scan"] for i in await top_level(alice)] == ["clean"]

    assert await top_level(Client(space, person("bob"))) == [], "only the uploader sees it (I-5)"

    removed = await alice.json("DELETE", f"/api/v1/files/{item['id']}")
    assert removed.status_code == 204
    assert await top_level(alice) == []
    trash = await alice.json("GET", "/api/v1/files/trash")
    assert [t["id"] for t in trash.json()] == [item["id"]], "restorable for 30 days"


async def test_the_same_name_twice_is_numbered_like_a_desktop() -> None:
    alice = Client(FakeFileSpace(), person("alice"))
    for _ in range(3):
        assert (await chat_upload(alice, "notes.pdf")).status_code == 201
    names = sorted(i["name"] for i in await top_level(alice))
    assert names == ["notes (2).pdf", "notes (3).pdf", "notes.pdf"]


async def test_a_full_file_space_refuses_the_chat_upload() -> None:
    space = FakeFileSpace()
    space.quotas[(ORG, uid("alice"))] = 10
    answer = await chat_upload(Client(space, person("alice")), "big.pdf")
    assert (answer.status_code, answer.json()["code"]) == (413, "quota_exceeded")


async def test_the_listing_says_how_far_lens_has_read_the_file() -> None:
    space = FakeFileSpace()
    alice = Client(space, person("alice"))
    object_id = UUID((await chat_upload(alice, "tariff.pdf")).json()["fileId"])
    space.readings[object_id] = "reading"
    assert [i["reading"] for i in await top_level(alice)] == ["reading"]
    space.readings[object_id] = "failed"
    assert [i["reading"] for i in await top_level(alice)] == ["failed"]


@pytest.mark.parametrize(
    ("name", "n", "expected"),
    [
        ("bill.pdf", 2, "bill (2).pdf"),
        ("report.final.docx", 3, "report.final (3).docx"),
        ("README", 2, "README (2)"),
        (".env", 2, ".env (2)"),
        ("x" * 251 + ".pdf", 12, "x" * 246 + " (12).pdf"),
    ],
)
def test_numbered_keeps_the_extension_and_the_limit(name: str, n: int, expected: str) -> None:
    got = numbered(name, n).value
    assert got == expected
    assert len(got) <= 255
