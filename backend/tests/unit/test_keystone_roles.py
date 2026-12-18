"""Keystone: roles, permissions and admin roles withheld after a weak sign-in (AD-US-17).

ADR 0011 decision 13: the role table matches the admin console prototype; platform and
security admins need a security key, and admin work needs a console session.
"""

from __future__ import annotations

import ast
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from tests.unit.test_keystone import USERS, client, setup
from utinix.api.app import create_app
from utinix.api.auth import require_permission
from utinix.keystone import ROLE_PERMISSIONS, Keystone, Level, Permission
from utinix.keystone.access import split_roles
from utinix.keystone.fakes import FakeOidcProvider
from utinix.vault.fakes import FakeSessionStore

P = Permission


def test_the_role_table_matches_the_admin_console_prototype() -> None:
    assert {
        "platform_admin": {
            P.MANAGE_PLATFORM, P.MANAGE_USERS, P.EDIT_GUARDRAILS, P.EDIT_ASSISTANTS,
            P.EDIT_KNOWLEDGE, P.VIEW_DASHBOARDS,
        },
        "security_admin": {
            P.MANAGE_PLATFORM, P.EDIT_GUARDRAILS, P.VIEW_DASHBOARDS, P.VIEW_AUDIT_LOG,
        },
        "assistant_owner": {P.EDIT_ASSISTANTS, P.EDIT_KNOWLEDGE, P.VIEW_DASHBOARDS},
        "knowledge_owner": {P.EDIT_KNOWLEDGE, P.VIEW_DASHBOARDS},
        "budget_owner": {P.VIEW_DASHBOARDS},
        "auditor": {P.VIEW_DASHBOARDS, P.VIEW_AUDIT_LOG},
    } == ROLE_PERMISSIONS  # fmt: skip


def test_the_roles_are_the_ones_the_identity_schema_allows() -> None:
    """Migration 0004's role check, read without running it; `member` holds no role."""
    migration = Path(__file__).parents[2] / "migrations/versions/20261215_0004_identity.py"
    [roles] = [
        ast.literal_eval(node.value)
        for node in ast.parse(migration.read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "ADMIN_ROLES" for t in node.targets)
    ]
    assert set(ROLE_PERMISSIONS) == set(roles) - {"member"}


def test_an_admin_role_is_withheld_below_a_security_key_and_held_with_one() -> None:
    levels = {"platform_admin": Level.PHISHING_RESISTANT}
    roles = {"platform_admin", "knowledge_owner"}
    assert split_roles(roles, Level.MFA, levels) == ({"knowledge_owner"}, {"platform_admin"})
    assert split_roles(roles, Level.PHISHING_RESISTANT, levels) == (roles, set())


def roles_setup(roles: frozenset[str]) -> tuple[FakeOidcProvider, Keystone]:
    provider, _, keystone = setup()
    store = FakeSessionStore(known_groups=frozenset({"all-staff"}), roles={"KP00109": roles})
    return provider, Keystone(keystone.config, provider, store)


async def sign_in(
    http: httpx.AsyncClient, provider: FakeOidcProvider, acr: str, **params: str
) -> None:
    provider.users["owner"] = {**USERS["owner"], "acr": acr}
    provider.next_user = "owner"
    begun = await http.get("/auth/login", params=params)
    code, state = provider.authorize(begun.headers["location"])
    done = await http.get("/auth/callback", params={"code": code, "state": state})
    assert done.status_code == 200, done.text


@pytest.mark.parametrize(
    ("acr", "roles", "withheld", "role"),
    [
        ("mfa", [], ["platform_admin"], "member"),
        ("phr", ["platform_admin"], [], "org-admin"),
    ],
)
async def test_me_lists_withheld_roles_until_a_security_key_step_up(
    acr: str, roles: list[str], withheld: list[str], role: str
) -> None:
    provider, keystone = roles_setup(frozenset({"platform_admin"}))
    async with client(keystone) as http:
        await sign_in(http, provider, acr, app="console")
        me = (await http.get("/api/v1/me")).json()
    assert me["flags"]["roles"] == roles
    assert me["flags"]["withheld_roles"] == withheld
    assert me["user"]["role"] == role
    assert ("manage-users" in me["flags"]["permissions"]) is (acr == "phr")


def guarded(keystone: Keystone) -> FastAPI:
    """A console route that needs `view-audit-log`, behind the real sign-in routes."""
    app = create_app(keystone=keystone)

    @app.get("/test/audit")
    async def audit(request: Request) -> JSONResponse:
        who = await require_permission(request, Permission.VIEW_AUDIT_LOG)
        return who if isinstance(who, JSONResponse) else JSONResponse({"ok": True})

    return app


@pytest.mark.parametrize(
    ("roles", "app", "status", "code"),
    [
        ({"auditor"}, "console", 200, None),
        ({"auditor"}, "workspace", 403, "console_sign_in_required"),
        ({"knowledge_owner"}, "console", 403, "forbidden"),
        ({"platform_admin"}, "console", 403, "forbidden"),  # admins do not read the audit log
    ],
)
async def test_admin_work_needs_a_console_session_and_the_permission(
    roles: set[str], app: str, status: int, code: str | None
) -> None:
    provider, keystone = roles_setup(frozenset(roles))
    transport = httpx.ASGITransport(app=guarded(keystone))
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as http:
        await sign_in(http, provider, "phr", app=app)
        reply = await http.get("/test/audit")
    assert reply.status_code == status
    if code:
        assert reply.json()["code"] == code
