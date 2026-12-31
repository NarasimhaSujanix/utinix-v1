"""Chat behind a real Keystone session: the session decides who asks and what they may read
(I-2, I-5), and the POST needs its CSRF token (#98)."""

from __future__ import annotations

import uuid
from dataclasses import replace

import httpx

from tests.unit.test_api_chat import LANE, ORG, QUESTION, answer, events, services
from tests.unit.test_keystone import CLIENT, CONFIG, ISSUER, sign_in
from utinix.api.app import create_app
from utinix.api.auth import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from utinix.keystone import Keystone
from utinix.keystone.fakes import FakeOidcProvider
from utinix.vault.fakes import FakeSessionStore

# The document's own organisation, so that only the groups decide who may read it.
SAME_ORG = replace(CONFIG, org_id=ORG)
USERS: dict[str, dict[str, object]] = {
    "in-audience": {"sub": "kc-1", "employee_id": "KP1", "groups": ["billing"], "acr": "mfa"},
    "outside": {"sub": "kc-2", "employee_id": "KP2", "groups": ["hr"], "acr": "mfa"},
}


async def chat_app() -> tuple[FakeOidcProvider, httpx.AsyncClient]:
    """The chat routes with no dev principal: only a Keystone session can name the caller."""
    provider = FakeOidcProvider(ISSUER, CLIENT, users=USERS)
    store = FakeSessionStore(known_groups=frozenset({"billing", "hr"}))
    app = create_app(
        await services(LANE, answer(), principal=False),
        keystone=Keystone(SAME_ORG, provider, store),
    )
    transport = httpx.ASGITransport(app=app)
    return provider, httpx.AsyncClient(transport=transport, base_url="https://testserver")


async def ask(
    http: httpx.AsyncClient, extra: dict[str, str] | None = None, *, csrf: bool = True
) -> httpx.Response:
    headers = {CSRF_HEADER: http.cookies[CSRF_COOKIE]} if csrf else {}
    return await http.post(
        f"/api/v1/chats/{uuid.uuid4()}/messages",
        json={"content": QUESTION},
        headers={**headers, **(extra or {})},
    )


async def test_chat_without_a_session_is_401() -> None:
    _, client = await chat_app()
    async with client as http:
        missing = await ask(http, csrf=False)
        http.cookies.set(SESSION_COOKIE, "x" * 43, domain="testserver")
        forged = await ask(http, csrf=False)
    for refused in (missing, forged):
        assert refused.status_code == 401
        assert refused.json()["code"] == "unauthenticated"


async def test_chat_with_a_session_but_no_csrf_token_is_403() -> None:
    provider, client = await chat_app()
    async with client as http:
        await sign_in(http, provider, "in-audience")
        missing = await ask(http, csrf=False)
        wrong = await ask(http, {CSRF_HEADER: "not-the-token"}, csrf=False)
    for refused in (missing, wrong):
        assert refused.status_code == 403
        assert refused.json()["code"] == "csrf_failed"


async def test_a_signed_in_user_in_the_audience_gets_a_cited_answer() -> None:
    provider, client = await chat_app()
    async with client as http:
        await sign_in(http, provider, "in-audience")
        response = await ask(http)
    assert response.status_code == 200
    got = events(response)
    assert got[-1]["outcome"] == "answered"
    assert [e for e in got if e["type"] == "citation"]


async def test_the_sessions_groups_decide_what_chat_may_read() -> None:
    """Headers that claim another user or group change nothing (I-2, I-5)."""
    provider, client = await chat_app()
    async with client as http:
        await sign_in(http, provider, "outside")
        response = await ask(http, {"X-User-Id": "KP1", "X-Groups": "billing"})
    assert response.status_code == 200
    got = events(response)
    assert got[-1]["refusal_type"] == "not_found"
    assert not [e for e in got if e["type"] == "citation"]


async def test_chat_after_sign_out_is_401() -> None:
    provider, client = await chat_app()
    async with client as http:
        await sign_in(http, provider, "in-audience")
        token, csrf = http.cookies[SESSION_COOKIE], http.cookies[CSRF_COOKIE]
        await http.post("/auth/logout", headers={CSRF_HEADER: csrf})
        http.cookies.set(SESSION_COOKIE, token, domain="testserver")  # a copied cookie
        replayed = await ask(http, {CSRF_HEADER: csrf}, csrf=False)
    assert replayed.status_code == 401
