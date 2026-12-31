"""Keystone: sign-in, refusal and sign-out reach the audit store, as codes only (I-1, I-11)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx
import pytest

from tests.unit.test_keystone import CSRF_COOKIE, CSRF_HEADER, setup, sign_in
from utinix.api.app import create_app
from utinix.api.auth import LOGIN_COOKIE, SESSION_COOKIE
from utinix.keystone import Principal
from utinix.keystone.fakes import FakeOidcProvider
from utinix.vault.fakes import FakeAuditRepository


@dataclass
class Services:
    """The two things sign-in audit takes from the chat services."""

    audit: FakeAuditRepository

    def actor_hmac(self, principal: Principal) -> str:
        return f"hmac-of-{principal.user_id}"[:40]


def audited(repo: FakeAuditRepository) -> tuple[FakeOidcProvider, httpx.AsyncClient]:
    provider, _, keystone = setup()
    app = create_app(keystone=keystone)
    app.state.chat = Services(repo)
    transport = httpx.ASGITransport(app=app)
    return provider, httpx.AsyncClient(transport=transport, base_url="https://testserver")


async def test_a_sign_in_and_a_sign_out_are_audited_without_names() -> None:
    repo = FakeAuditRepository()
    provider, http = audited(repo)
    async with http as browser:
        await sign_in(browser, provider, "hr-staff")
        await browser.post("/auth/logout", headers={CSRF_HEADER: browser.cookies[CSRF_COOKIE]})
    signed_in, signed_out = repo.events
    assert signed_in.action == "auth.sign_in.completed"
    assert signed_in.outcome == "success"
    assert signed_in.actor_kind == "user"
    assert signed_in.actor_hmac is not None
    assert dict(signed_in.details) == {"app": "workspace", "level": "mfa"}
    assert signed_out.action == "auth.sign_out"
    assert signed_out.actor_hmac == signed_in.actor_hmac
    for event in repo.events:
        assert "Hr Staff" not in repr(event)  # the display name never reaches the audit store
        assert "KP00047" not in repr(event)  # nor the employee id


async def test_a_refused_sign_in_is_audited_with_its_code_only() -> None:
    repo = FakeAuditRepository()
    _, http = audited(repo)
    async with http as browser:
        await browser.get("/auth/login")
        await browser.get("/auth/callback", params={"code": "c", "state": "s"})
    [refused] = repo.events
    assert refused.action == "auth.sign_in.refused"
    assert refused.outcome == "denied"
    assert refused.actor_kind == "system"
    assert dict(refused.details) == {"code": "state_mismatch"}


async def test_a_refusal_by_the_provider_is_audited_without_its_text() -> None:
    repo = FakeAuditRepository()
    provider, http = audited(repo)
    async with http as browser:
        start = await browser.get("/auth/login")
        _, state = provider.authorize(start.headers["location"])
        params = {"error": "access_denied", "state": state}
        answer = await browser.get("/auth/callback", params=params)
    assert answer.status_code == 400
    [refused] = repo.events
    assert refused.action == "auth.sign_in.refused"
    assert dict(refused.details) == {"code": "provider_refused"}
    assert "access_denied" not in repr(refused)


@pytest.mark.parametrize("state", [{}, {"state": "someone-elses"}])
async def test_an_error_the_provider_did_not_send_is_not_recorded_as_its_refusal(
    state: dict[str, str],
) -> None:
    """Any page can link to the callback with `error=`; only `state` ties it to the sign-in."""
    repo = FakeAuditRepository()
    _, http = audited(repo)
    async with http as browser:
        await browser.get("/auth/login")
        answer = await browser.get("/auth/callback", params={"error": "access_denied", **state})
    assert answer.json()["code"] == "provider_refused"  # the page shown does not change
    [refused] = repo.events
    assert dict(refused.details) == {"code": "state_mismatch"}


@pytest.mark.parametrize("params", [{"code": "c", "state": "s"}, {"error": "access_denied"}])
@pytest.mark.parametrize("cookie", [None, "forged.cookie"])
async def test_a_callback_no_sign_in_led_to_writes_no_row(
    params: dict[str, str], cookie: str | None
) -> None:
    """Anyone can call the callback, so it must not fill the 180-day store (#432)."""
    repo = FakeAuditRepository()
    _, http = audited(repo)
    headers = {"Cookie": f"{LOGIN_COOKIE}={cookie}"} if cookie else {}
    async with http as browser:
        answer = await browser.get("/auth/callback", params=params, headers=headers)
    assert answer.status_code == 400
    assert repo.events == []


@pytest.mark.parametrize("cookie", [None, "unknown-session"])
async def test_a_sign_out_without_a_session_writes_no_row(cookie: str | None) -> None:
    """Nobody signed out, so the audit trail must not say someone did (#432)."""
    repo = FakeAuditRepository()
    _, http = audited(repo)
    headers = {"Cookie": f"{SESSION_COOKIE}={cookie}"} if cookie else {}
    async with http as browser:
        answer = await browser.post("/auth/logout", headers=headers)
    assert answer.status_code == 200
    assert repo.events == []


async def test_a_broken_audit_store_does_not_block_sign_in() -> None:
    repo = FakeAuditRepository(broken=True)
    provider, http = audited(repo)
    async with http as browser:
        done = await sign_in(browser, provider, "hr-staff")
    assert done.status_code == 200
