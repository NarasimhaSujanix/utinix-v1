"""/api/v1/files and /admin/v1/files on Vault's fake file space: who sees what, the scan gate,
shares, trash and admin totals. Identity comes from the session only (I-2)."""

from __future__ import annotations

import json
import os
import tracemalloc
import zipfile
from collections.abc import AsyncIterator
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid5

import httpx
import pytest

from utinix.api import files as files_route
from utinix.api.app import create_app
from utinix.api.files import FileServices
from utinix.contracts.text import MaskedText
from utinix.keystone import Principal
from utinix.vault.api import scan_uploads
from utinix.vault.fakes import EICAR, FakeFileSpace, FakeVirusScanner
from utinix.vault.ports import Caller, Upload

ORG = UUID("0192f000-0000-7000-8000-00000000f11e")
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class Client:
    def __init__(self, space: FakeFileSpace | None, who: Principal) -> None:
        app = create_app(None, files=FileServices(lambda _org: space) if space else None)
        app.state.dev_principal = who
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    async def json(self, method: str, path: str, body: object = None) -> httpx.Response:
        content = None if body is None else json.dumps(body)
        return await self.http.request(
            method, path, content=content, headers={"Content-Type": "application/json"}
        )

    async def upload(self, name: str, data: bytes, folder: str | None = None) -> httpx.Response:
        return await self.http.post(
            "/api/v1/files",
            params={"folder": folder} if folder else None,
            content=data,
            headers={"X-File-Name": quote(name), "Content-Type": "text/plain"},
        )


def person(name: str, *, groups: tuple[str, ...] = (), roles: tuple[str, ...] = ()) -> Principal:
    return Principal(name, ORG, frozenset(groups), roles=frozenset(roles), app="console")


def uid(name: str) -> UUID:
    return uuid5(ORG, name)


async def test_without_file_services_every_route_says_disabled() -> None:
    answer = await Client(None, person("alice")).json("GET", "/api/v1/files")
    assert (answer.status_code, answer.json()["code"]) == (503, "files_disabled")


async def test_upload_waits_for_the_scan_then_downloads_as_an_attachment() -> None:
    space = FakeFileSpace()
    alice = Client(space, person("alice"))
    made = await alice.upload("Report 9876543210.txt", b"hello")
    assert made.status_code == 201
    item: dict[str, Any] = made.json()
    assert (item["scan"], item["access"], item["ownerIsMe"]) == ("pending", "owner", True)
    assert "9876543210" not in item["name"]  # masked at ingress (I-6)
    early = await alice.json("GET", f"/api/v1/files/{item['id']}/content")
    assert (early.status_code, early.json()["code"]) == (409, "file_not_ready")

    bad = (await alice.upload("bad.txt", b"x" + EICAR)).json()
    await scan_uploads(space.objects, FakeVirusScanner())
    got = await alice.json("GET", f"/api/v1/files/{item['id']}/content")
    assert got.content == b"hello"
    assert got.headers["content-disposition"].startswith("attachment;")
    assert got.headers["x-content-type-options"] == "nosniff"
    blocked = await alice.json("GET", f"/api/v1/files/{bad['id']}/content")
    assert (blocked.status_code, blocked.json()["code"]) == (403, "file_blocked")


async def test_others_see_nothing_until_shared_and_view_cannot_add() -> None:
    space = FakeFileSpace()
    alice, bob = Client(space, person("alice")), Client(space, person("bob", groups=("ops",)))
    folder = (await alice.json("POST", "/api/v1/files/folders", {"name": "Plans"})).json()
    await alice.upload("a.txt", b"a", folder["id"])
    hidden = await bob.json("GET", "/api/v1/files", None)
    assert hidden.json()["items"] == []
    assert (await bob.json("GET", f"/api/v1/files/{folder['id']}")).status_code == 404

    shared = await alice.json(
        "POST", f"/api/v1/files/{folder['id']}/shares", {"access": "view", "group": "ops"}
    )
    assert shared.status_code == 201
    mine = await bob.json("GET", "/api/v1/files/shared")
    assert [i["name"] for i in mine.json()] == ["Plans"]
    inside = (await bob.json("GET", f"/api/v1/files?folder={folder['id']}")).json()
    assert [i["name"] for i in inside["items"]] == ["a.txt"]
    assert [p["name"] for p in inside["path"]] == ["Plans"]
    refused = await bob.upload("b.txt", b"b", folder["id"])
    assert (refused.status_code, refused.json()["code"]) == (403, "view_only")
    not_owner = await bob.json(
        "POST",
        f"/api/v1/files/{folder['id']}/shares",
        {"access": "edit", "personId": str(uid("c"))},
    )
    assert (not_owner.status_code, not_owner.json()["code"]) == (403, "forbidden")

    share_id = shared.json()["id"]
    assert (await alice.json("DELETE", f"/api/v1/files/shares/{share_id}")).status_code == 204
    assert (await bob.json("GET", "/api/v1/files/shared")).json() == []


async def test_names_rename_move_trash_and_restore() -> None:
    space = FakeFileSpace()
    alice = Client(space, person("alice"))
    a = (await alice.json("POST", "/api/v1/files/folders", {"name": "A"})).json()
    dup = await alice.json("POST", "/api/v1/files/folders", {"name": "a"})
    assert (dup.status_code, dup.json()["code"]) == (409, "name_taken")
    slash = await alice.json("POST", "/api/v1/files/folders", {"name": "x/y"})
    assert slash.status_code == 422
    b = (await alice.json("POST", "/api/v1/files/folders", {"name": "B"})).json()
    moved = await alice.json("PATCH", f"/api/v1/files/{b['id']}", {"folder": a["id"]})
    assert moved.json()["parentId"] == a["id"]
    loop = await alice.json("PATCH", f"/api/v1/files/{a['id']}", {"folder": b["id"]})
    assert (loop.status_code, loop.json()["code"]) == (422, "invalid_move")
    renamed = await alice.json("PATCH", f"/api/v1/files/{a['id']}", {"name": "Alpha"})
    assert renamed.json()["name"] == "Alpha"

    assert (await alice.json("DELETE", f"/api/v1/files/{a['id']}")).status_code == 204
    trash = (await alice.json("GET", "/api/v1/files/trash")).json()
    assert [t["name"] for t in trash] == ["Alpha"]
    back = await alice.json("POST", f"/api/v1/files/{a['id']}:restore")
    assert back.json()["trashedAt"] is None


async def test_quota_is_enforced_and_admins_see_totals_only() -> None:
    space = FakeFileSpace()
    space.people[uid("alice")] = "Alice"
    alice = Client(space, person("alice"))
    admin = Client(space, person("root", roles=("platform_admin",)))
    await alice.upload("one.txt", b"12345")
    usage = (await alice.json("GET", "/api/v1/files/usage")).json()
    assert (usage["files"], usage["bytes"]) == (1, 5)

    assert (await alice.json("GET", "/admin/v1/files/usage")).status_code == 403
    rows = (await admin.json("GET", "/admin/v1/files/usage")).json()
    assert rows == [
        {"userId": str(uid("alice")), "name": "Alice", "files": 1, "bytes": 5,
         "trashedBytes": 0, "bytesLimit": usage["bytesLimit"]}
    ]  # fmt: skip
    set_ = await admin.json("PUT", f"/admin/v1/files/quotas/{uid('alice')}", {"bytesLimit": 6})
    assert set_.status_code == 204
    full = await alice.upload("two.txt", b"12")
    assert (full.status_code, full.json()["code"]) == (413, "quota_exceeded")


async def test_directory_never_takes_identity_from_the_request() -> None:
    space = FakeFileSpace()
    space.people.update({uid("alice"): "Alice", uid("priya"): "Priya Shah"})
    space.groups.add("priya-team")
    alice = Client(space, person("alice"))
    found = (await alice.json("GET", "/api/v1/files/directory?q=pri")).json()
    assert [(m["kind"], m["name"]) for m in found] == [
        ("person", "Priya Shah"),
        ("group", "priya-team"),
    ]
    assert "id" not in found[1]  # optional, never null
    assert (await alice.json("GET", "/api/v1/files/directory?q=ali")).json() == []
    sneaky = await alice.json("POST", "/api/v1/files/folders", {"name": "X", "userId": "bob"})
    assert sneaky.status_code == 422  # extra fields are refused, never read (I-2)


async def test_admins_see_which_store_and_file_flow_the_server_runs() -> None:
    space = FakeFileSpace()
    app = create_app(None, files=FileServices(lambda _org: space, "seaweedfs", "lens"))
    seen: list[tuple[int, object]] = []
    for who in (person("root", roles=("platform_admin",)), person("alice")):
        app.state.dev_principal = who
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            got = await http.get("/admin/v1/files/storage")
        seen.append((got.status_code, got.json().get("store", got.json().get("code"))))
    assert seen == [(200, "seaweedfs"), (403, "forbidden")]
    default = FileServices(lambda _org: space)
    assert (default.store, default.file_flow) == ("local", "normal")


@pytest.mark.parametrize("name", ["a\x01b.txt", "a/b.txt", "a\\b.txt", "..", " "])
async def test_a_bad_name_is_refused_before_the_file_is_read(name: str) -> None:
    space = FakeFileSpace()
    read = False

    async def body() -> AsyncIterator[bytes]:
        nonlocal read
        read = True
        yield b"hello"

    answer = await Client(space, person("alice")).http.post(
        "/api/v1/files", content=body(), headers={"X-File-Name": quote(name, safe="")}
    )
    assert (answer.status_code, answer.json()["code"]) == (422, "invalid_name")
    assert not read
    assert space.entries == {}


def _docx() -> bytes:
    made = BytesIO()
    with zipfile.ZipFile(made, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<w:document/>")
    return made.getvalue()


async def test_the_type_comes_from_the_bytes_not_from_the_client() -> None:
    alice = Client(FakeFileSpace(), person("alice"))  # `upload` always claims text/plain
    for name, data, mime in (
        ("notes.txt", b"%PDF-1.7\n%fake", "application/pdf"),
        ("report.bin", _docx(), DOCX),
        ("a.txt", b"hello", "text/plain"),
        ("odd", b"\x00\x01\x02\x03", "application/octet-stream"),
    ):
        made = await alice.upload(name, data)
        assert (made.status_code, made.json()["mime"]) == (201, mime), name


async def test_a_large_upload_is_spooled_to_disk_and_refused_past_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The API never holds the file: peak memory stays far below its size."""
    block, blocks = b"x" * (1024 * 1024), 48
    sizes: list[int] = []

    class Sink(FakeFileSpace):
        async def add_file(
            self, who: Caller, parent: UUID | None, name: MaskedText, data: Upload, mime: str
        ) -> UUID:
            assert not isinstance(data, bytes)
            sizes.append(data.seek(0, 2))
            return await super().add_file(who, parent, name, b"stored", mime)

    async def body() -> AsyncIterator[bytes]:
        for _ in range(blocks):
            yield block

    space = Sink()
    app = create_app(None, files=FileServices(lambda _org: space, spool=tmp_path))
    app.state.dev_principal = person("alice")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        tracemalloc.start()
        try:
            made = await http.post(
                "/api/v1/files", content=body(), headers={"X-File-Name": "big.bin"}
            )
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert made.status_code == 201
        assert sizes == [blocks * len(block)]
        assert peak < 12 * len(block)

        monkeypatch.setattr(files_route, "MAX_UPLOAD_BYTES", 2 * len(block))
        refused = await http.post(
            "/api/v1/files", content=body(), headers={"X-File-Name": "big2.bin"}
        )
    assert (refused.status_code, refused.json()["code"]) == (413, "too_large")
    assert os.listdir(tmp_path) == [], "nothing is left behind"
