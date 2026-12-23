"""Keystone: the read-only Directory & SSO settings for the admin console (AD-US-28)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator

from tests.unit.test_keystone import USERS, client, setup
from utinix.api.app import create_app
from utinix.keystone import Keystone
from utinix.keystone.fakes import FakeOidcProvider
from utinix.vault.fakes import FakeSessionStore

ADMIN = Path(__file__).parents[3] / "contracts" / "openapi" / "admin.yaml"


def keystone_with(roles: frozenset[str]) -> tuple[FakeOidcProvider, Keystone]:
    provider, _, keystone = setup()
    store = FakeSessionStore(known_groups=frozenset({"all-staff"}), roles={"KP00109": roles})
    return provider, Keystone(keystone.config, provider, store)


async def read_settings(
    roles: frozenset[str], *, app: str = "console", acr: str = "phr"
) -> httpx.Response:
    provider, keystone = keystone_with(roles)
    provider.users["owner"] = {**USERS["owner"], "acr": acr}
    provider.next_user = "owner"
    async with client(keystone) as http:
        begun = await http.get("/auth/login", params={"app": app})
        code, state = provider.authorize(begun.headers["location"])
        await http.get("/auth/callback", params={"code": code, "state": state})
        return await http.get("/admin/v1/directory")


def schema() -> dict[str, Any]:
    spec = cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))
    return {
        "$ref": "#/components/schemas/DirectorySettings",
        "components": spec["components"],
    }


async def test_a_platform_admin_reads_the_provider_and_sign_in_policy() -> None:
    reply = await read_settings(frozenset({"platform_admin"}))
    assert reply.status_code == 200, reply.text
    body = reply.json()
    validator: Any = Draft202012Validator(schema())  # jsonschema's stubs leave validate untyped
    validator.validate(body)
    assert body["provider"]["client_id"] == "utinix-api"
    assert body["provider"]["subject_claim"] == "employee_id"
    assert body["sign_in"]["apps"] == [
        {"app": "console", "idle_minutes": 30, "min_level": "mfa"},
        {"app": "workspace", "idle_minutes": 480, "min_level": "mfa"},
    ]
    assert body["sign_in"]["role_levels"] == {"platform_admin": "phr", "security_admin": "phr"}
    assert body["editable"] is False
    assert reply.headers["cache-control"] == "no-store"


async def test_no_secret_is_ever_returned() -> None:
    reply = await read_settings(frozenset({"platform_admin"}))
    text = reply.text.lower()
    assert "secret" not in text
    assert "state_key" not in text


@pytest.mark.parametrize(
    ("roles", "app", "acr", "status", "code"),
    [
        ({"auditor"}, "console", "phr", 403, "forbidden"),  # no manage-platform
        ({"platform_admin"}, "workspace", "phr", 403, "console_sign_in_required"),
        ({"platform_admin"}, "console", "mfa", 403, "forbidden"),  # role withheld below a key
    ],
)
async def test_others_are_refused(
    roles: set[str], app: str, acr: str, status: int, code: str
) -> None:
    reply = await read_settings(frozenset(roles), app=app, acr=acr)
    assert reply.status_code == status
    assert reply.json()["code"] == code


async def test_without_a_session_or_sign_in_it_is_refused() -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        anonymous = await http.get("/admin/v1/directory")
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as http:
        unconfigured = await http.get("/admin/v1/directory")
    assert anonymous.status_code == 401
    assert unconfigured.status_code == 503
