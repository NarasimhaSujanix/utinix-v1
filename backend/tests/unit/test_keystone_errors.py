"""Keystone: provider outages, sign-out edge cases and odd input never give a 500 (#82)."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx

from tests.unit.test_keystone import (
    CONFIG,
    CSRF_COOKIE,
    CSRF_HEADER,
    IDLE,
    SESSION_COOKIE,
    USERS,
    client,
    setup,
    sign_in,
)
from utinix.keystone import Keystone
from utinix.keystone.fakes import FakeOidcProvider
from utinix.vault.fakes import FakeSessionStore


class ProviderDown(FakeOidcProvider):
    """Discovery fails, as `relay.oidc` reports it: `ConnectionError`."""

    down: bool = False

    async def authorization_endpoint(self) -> str:
        if self.down:
            raise ConnectionError("OIDC discovery failed")
        return await super().authorization_endpoint()

    async def end_session_endpoint(self) -> str | None:
        if self.down:
            raise ConnectionError("OIDC discovery failed")
        return await super().end_session_endpoint()


def outage() -> tuple[ProviderDown, FakeSessionStore, Keystone]:
    provider = ProviderDown(CONFIG.issuer, CONFIG.client_id, users=dict(USERS))
    store = FakeSessionStore(known_groups=frozenset({"all-staff", "hr"}))
    return provider, store, Keystone(CONFIG, provider, store)


def cleared(response: httpx.Response) -> set[str]:
    """Cookie names the response deletes (Max-Age=0)."""
    return {
        h.split("=", 1)[0]
        for h in response.headers.get_list("set-cookie")
        if "max-age=0" in h.lower()
    }


async def test_sign_in_with_the_provider_down_is_a_503_not_a_500() -> None:
    provider, _, keystone = outage()
    provider.down = True
    async with client(keystone) as http:
        start = await http.get("/auth/login")
    assert start.status_code == 503
    assert start.json()["code"] == "sign_in_unavailable"


async def test_sign_out_with_the_provider_down_still_ends_the_session_and_clears_cookies() -> None:
    provider, store, keystone = outage()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        provider.down = True
        done = await http.post("/auth/logout", headers={CSRF_HEADER: http.cookies[CSRF_COOKIE]})
    assert done.status_code == 200
    assert done.json() == {}
    assert {SESSION_COOKIE, CSRF_COOKIE} <= cleared(done)
    assert not store.sessions


async def test_sign_out_after_an_idle_timeout_clears_the_cookies() -> None:
    provider, store, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        store.now += IDLE + timedelta(seconds=1)
        done = await http.post("/auth/logout")  # no live session, so no CSRF token needed
    assert done.status_code == 200
    assert {SESSION_COOKIE, CSRF_COOKIE} <= cleared(done)


async def test_a_live_session_still_needs_the_csrf_token_to_sign_out() -> None:
    provider, store, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        refused = await http.post("/auth/logout")
    assert refused.status_code == 403
    assert refused.json()["code"] == "csrf_failed"
    assert store.sessions  # another site cannot sign the user out


async def test_the_logout_url_names_the_client_and_where_to_come_back() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        done = await http.post("/auth/logout", headers={CSRF_HEADER: http.cookies[CSRF_COOKIE]})
    logout_url: str = done.json()["logout_url"]
    url = urlparse(logout_url)
    query = parse_qs(url.query)
    assert url.path.endswith("/protocol/openid-connect/logout")
    assert query["client_id"] == [CONFIG.client_id]
    assert query["post_logout_redirect_uri"] == ["https://testserver/"]


async def test_a_non_ascii_session_cookie_or_csrf_token_is_refused_not_a_500() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        raw = f"{SESSION_COOKIE}=\u00e9t\u00e9".encode()  # httpx sends header bytes as they are
        me = await http.get("/api/v1/me", headers={b"Cookie": raw})
        await sign_in(http, provider, "hr-staff")
        post = await http.post("/auth/logout", headers={CSRF_HEADER.encode(): "\u00e9".encode()})
    assert me.status_code == 401
    assert post.status_code == 403


async def test_a_non_ascii_state_is_refused_not_a_500() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        provider.next_user = "hr-staff"
        start = await http.get("/auth/login")
        code, _ = provider.authorize(start.headers["location"])
        done = await http.get("/auth/callback", params={"code": code, "state": "\u00e9tat"})
    assert done.status_code == 400
    assert done.json()["code"] == "state_mismatch"


async def test_an_email_the_database_would_refuse_is_dropped_not_a_failed_sign_in() -> None:
    provider, store, keystone = setup()
    provider.users["hr-staff"] = {**USERS["hr-staff"], "email": "a@b@c"}
    async with client(keystone) as http:
        done = await sign_in(http, provider, "hr-staff")
    assert done.status_code == 200
    [(sign_in_row, _, _)] = store.sessions.values()
    assert sign_in_row.email is None


async def test_signing_in_again_ends_the_earlier_session() -> None:
    provider, store, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        first = http.cookies[SESSION_COOKIE]
        await sign_in(http, provider, "hr-staff")
        second = http.cookies[SESSION_COOKIE]
    assert first != second
    assert len(store.sessions) == 1
