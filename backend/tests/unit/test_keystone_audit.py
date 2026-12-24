"""Keystone: sign-in, refusal and sign-out reach the audit store, as codes only (I-1, I-11)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from tests.unit.test_keystone import CSRF_COOKIE, CSRF_HEADER, setup, sign_in
from utinix.api.app import create_app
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
        await browser.get("/auth/callback", params={"code": "c", "state": "s"})
    [refused] = repo.events
    assert refused.action == "auth.sign_in.refused"
    assert refused.outcome == "denied"
    assert refused.actor_kind == "system"
    assert dict(refused.details) == {"code": "login_state_missing"}


async def test_a_broken_audit_store_does_not_block_sign_in() -> None:
    repo = FakeAuditRepository(broken=True)
    provider, http = audited(repo)
    async with http as browser:
        done = await sign_in(browser, provider, "hr-staff")
    assert done.status_code == 200
