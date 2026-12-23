"""Keystone: OIDC code + PKCE sign-in, the BFF session cookie, CSRF and role checks (SH-13).

Runs the real routes against fakes: `FakeOidcProvider` plays Keycloak and the browser's trip to
it, `FakeSessionStore` keeps migration 0014's rules in memory.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from utinix.api.app import create_app
from utinix.api.auth import CSRF_COOKIE, CSRF_HEADER, LOGIN_COOKIE, SESSION_COOKIE
from utinix.keystone import WORKSPACE, AppPolicy, Keystone, KeystoneConfig, Level, SignInError
from utinix.keystone.fakes import FakeOidcProvider, unsigned_id_token
from utinix.keystone.internal.oidc import (
    LoginState,
    digest,
    pkce_challenge,
    safe_return_to,
    verify_id_token,
)
from utinix.vault.fakes import FakeSessionStore
from utinix_server.main import keystone_config_from_env

ORG = uuid.UUID("0b3db4f6-2afe-503f-bb1f-37e7ecd948d9")
ISSUER = "https://idp.test/realms/utinix"
CLIENT = "utinix-api"
CONFIG = KeystoneConfig(
    issuer=ISSUER,
    client_id=CLIENT,
    redirect_uri="https://testserver/auth/callback",
    org_id=ORG,
    state_key=b"s" * 32,
    subject_claim="employee_id",
)
USERS: dict[str, dict[str, object]] = {
    "hr-staff": {"sub": "kc-1", "employee_id": "KP00047", "name": "Hr Staff",
                 "groups": ["/all-staff", "/hr"], "acr": "mfa"},
    "commercial-staff": {"sub": "kc-2", "employee_id": "KP00014", "name": "Commercial Staff",
                         "groups": ["all-staff", "commercial", "made-up-group"], "acr": "mfa"},
    "owner": {"sub": "kc-3", "employee_id": "KP00109", "groups": ["all-staff", "safety"],
              "acr": "mfa"},
}  # fmt: skip
IDLE = CONFIG.apps[WORKSPACE].idle_timeout
SHORT_IDLE = timedelta(minutes=30)
KNOWN = frozenset({"all-staff", "hr", "commercial", "safety"})


def setup() -> tuple[FakeOidcProvider, FakeSessionStore, Keystone]:
    provider = FakeOidcProvider(ISSUER, CLIENT, users=USERS)
    store = FakeSessionStore(known_groups=KNOWN, roles={"KP00109": frozenset({"knowledge_owner"})})
    return provider, store, Keystone(CONFIG, provider, store)


def client(keystone: Keystone) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=create_app(keystone=keystone))
    return httpx.AsyncClient(transport=transport, base_url="https://testserver")


async def sign_in(
    http: httpx.AsyncClient, provider: FakeOidcProvider, user: str, return_to: str = "/"
) -> httpx.Response:
    provider.next_user = user
    start = await http.get("/auth/login", params={"return_to": return_to})
    assert start.status_code == 302
    code, state = provider.authorize(start.headers["location"])
    return await http.get("/auth/callback", params={"code": code, "state": state})


def cookie_header(response: httpx.Response, name: str) -> str:
    [header] = [h for h in response.headers.get_list("set-cookie") if h.startswith(f"{name}=")]
    return header.lower()


async def test_login_redirects_with_pkce_s256_and_a_nonce() -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        start = await http.get("/auth/login")
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["code_challenge"][0]) == 43  # base64url sha256
    assert query["nonce"]
    assert query["state"]
    assert query["response_type"] == ["code"]
    login = cookie_header(start, LOGIN_COOKIE)
    assert "httponly" in login
    assert "secure" in login
    assert "samesite=lax" in login


async def test_sign_in_sets_a_host_only_httponly_strict_session_cookie() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        done = await sign_in(http, provider, "hr-staff", return_to="/chats")
    assert done.status_code == 200
    assert 'url=/chats"' in done.text
    session = cookie_header(done, SESSION_COOKIE)
    assert "httponly" in session
    assert "secure" in session
    assert "samesite=strict" in session
    assert "path=/" in session
    assert "domain=" not in session  # __Host- cookies carry no Domain
    csrf = cookie_header(done, CSRF_COOKIE)
    assert "httponly" not in csrf  # the page reads it to echo in X-CSRF-Token
    assert "samesite=strict" in csrf


async def test_the_browser_never_receives_a_provider_token() -> None:
    """I-3: only an opaque session id and a CSRF token leave the API."""
    provider, store, keystone = setup()
    async with client(keystone) as http:
        done = await sign_in(http, provider, "hr-staff")
    for header in done.headers.get_list("set-cookie"):
        value = header.split(";", 1)[0].split("=", 1)[1]
        assert value.count(".") < 2, "looks like a JWT"
    assert "eyJ" not in done.text
    [stored] = store.sessions
    assert stored == digest(http.cookies[SESSION_COOKIE])  # only the hash is kept


async def test_me_returns_the_session_user_with_directory_groups_only() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "commercial-staff")
        me = await http.get("/api/v1/me")
    assert me.status_code == 200
    body = me.json()
    assert body["user"]["name"] == "Commercial Staff"
    assert body["user"]["role"] == "member"
    assert body["flags"]["groups"] == ["all-staff", "commercial"]  # made-up-group maps to nothing


async def test_keycloak_group_paths_become_group_names() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        me = await http.get("/api/v1/me")
    assert me.json()["flags"]["groups"] == ["all-staff", "hr"]


async def test_identity_in_the_query_or_a_header_is_ignored() -> None:
    """I-2: only the session says who this is."""
    provider, store, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "commercial-staff")
        me = await http.get(
            "/api/v1/me",
            params={"user_id": "KP00047", "groups": "hr"},
            headers={"X-User-Id": "KP00047", "X-Groups": "hr"},
        )
    assert me.json()["user"]["id"] == str(store.users["KP00014"])
    assert "hr" not in me.json()["flags"]["groups"]


async def test_without_a_session_every_route_answers_401() -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        me = await http.get("/api/v1/me")
        http.cookies.set(SESSION_COOKIE, "x" * 43, domain="testserver")
        forged = await http.get("/api/v1/me")
        chat = await http.post(f"/api/v1/chats/{uuid.uuid4()}/messages", json={"content": "hi"})
    assert me.status_code == 401
    assert me.json()["code"] == "unauthenticated"
    assert forged.status_code == 401
    assert chat.status_code in {401, 503}


async def test_a_mutation_without_the_csrf_header_is_refused() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        bare = await http.post("/auth/logout")
        wrong = await http.post("/auth/logout", headers={CSRF_HEADER: "nope"})
        still = await http.get("/api/v1/me")
    assert bare.status_code == 403
    assert bare.json()["code"] == "csrf_failed"
    assert wrong.status_code == 403
    assert still.status_code == 200


async def test_sign_out_ends_the_session_and_clears_the_cookies() -> None:
    provider, store, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        token = http.cookies[SESSION_COOKIE]
        out = await http.post("/auth/logout", headers={CSRF_HEADER: http.cookies[CSRF_COOKIE]})
    async with client(keystone) as thief:
        thief.cookies.set(SESSION_COOKIE, token, domain="testserver")
        replay = await thief.get("/api/v1/me")
    assert out.status_code == 200
    assert out.json()["logout_url"].startswith(ISSUER)
    assert not store.sessions
    assert replay.status_code == 401


async def test_the_session_ends_after_its_idle_timeout() -> None:
    provider, store, _ = setup()
    short = {WORKSPACE: AppPolicy(SHORT_IDLE, Level.MFA)}
    keystone = Keystone(replace(CONFIG, apps=short), provider, store)
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        store.now += SHORT_IDLE - timedelta(minutes=1)
        active = await http.get("/api/v1/me")  # moves the idle clock
        store.now += SHORT_IDLE - timedelta(minutes=1)
        still = await http.get("/api/v1/me")
        store.now += SHORT_IDLE + timedelta(seconds=1)
        idle = await http.get("/api/v1/me")
    assert active.status_code == 200
    assert still.status_code == 200
    assert idle.status_code == 401


async def test_the_session_ends_at_its_absolute_expiry_even_when_active() -> None:
    provider, store, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        while store.now < datetime.now(UTC) + CONFIG.session_ttl:
            store.now += IDLE / 2
            await http.get("/api/v1/me")
        expired = await http.get("/api/v1/me")
    assert expired.status_code == 401


async def test_an_inactive_account_gets_no_session() -> None:
    provider, store, keystone = setup()
    store.inactive.add("KP00047")
    async with client(keystone) as http:
        done = await sign_in(http, provider, "hr-staff")
    assert done.status_code == 403
    assert done.json()["code"] == "account_inactive"
    assert SESSION_COOKIE not in done.headers.get("set-cookie", "")


async def test_a_callback_with_another_state_is_refused() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        provider.next_user = "hr-staff"
        start = await http.get("/auth/login")
        code, _ = provider.authorize(start.headers["location"])
        done = await http.get("/auth/callback", params={"code": code, "state": "forged"})
    assert done.status_code == 400
    assert done.json()["code"] == "state_mismatch"
    assert not provider.exchanged  # the code was never spent


async def test_a_callback_without_the_login_cookie_is_refused() -> None:
    """Login CSRF: a code started in another browser cannot complete in this one."""
    provider, _, keystone = setup()
    async with client(keystone) as attacker, client(keystone) as victim:
        provider.next_user = "hr-staff"
        start = await attacker.get("/auth/login")
        code, state = provider.authorize(start.headers["location"])
        done = await victim.get("/auth/callback", params={"code": code, "state": state})
    assert done.status_code == 400
    assert done.json()["code"] == "login_state_missing"


async def test_a_provider_error_is_not_echoed() -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        done = await http.get("/auth/callback", params={"error": "<script>x</script>"})
    assert done.status_code == 400
    assert "script" not in done.text


def test_a_tampered_or_old_login_cookie_is_refused() -> None:
    sealed = LoginState("s", "n", "v", "/", int(time.time()), CONFIG.redirect_uri).seal(
        CONFIG.state_key
    )
    body, mac = sealed.split(".")
    with pytest.raises(SignInError, match="login_state_invalid"):
        LoginState.open(f"{body}x.{mac}", CONFIG.state_key)
    with pytest.raises(SignInError, match="login_state_invalid"):
        LoginState.open(sealed, b"o" * 32)
    with pytest.raises(SignInError, match="login_expired"):
        LoginState.open(sealed, CONFIG.state_key, now=time.time() + 601)


@pytest.mark.parametrize(
    "target",
    ["//evil.test", "https://evil.test", "/\\evil.test", "evil", "", None, "/a\nb", "/" * 600],
)
def test_return_to_stays_on_this_site(target: str | None) -> None:
    assert safe_return_to(target) == "/"


def test_return_to_keeps_a_local_path() -> None:
    assert safe_return_to("/chats/1?x=2") == "/chats/1?x=2"


def _token(**overrides: object) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": ISSUER, "aud": CLIENT, "azp": CLIENT, "iat": now, "exp": now + 300,
        "nonce": "n1", "employee_id": "KP00047", "groups": ["hr"],
    }  # fmt: skip
    claims.update(overrides)
    return unsigned_id_token({k: v for k, v in claims.items() if v is not None})


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"iss": "http://other.test"}, "issuer_mismatch"),
        ({"aud": "someone-else"}, "audience_mismatch"),
        ({"aud": [CLIENT, "other"], "azp": "other"}, "azp_mismatch"),
        ({"nonce": "replayed"}, "nonce_mismatch"),
        ({"exp": int(time.time()) - 120}, "id_token_expired"),
        ({"iat": int(time.time()) + 600}, "id_token_from_future"),
        ({"employee_id": None}, "subject_missing"),
    ],
)
def test_id_token_claims_are_checked(overrides: dict[str, object], code: str) -> None:
    with pytest.raises(SignInError, match=code):
        verify_id_token(_token(**overrides), CONFIG, nonce="n1")


def test_a_malformed_id_token_is_refused() -> None:
    with pytest.raises(SignInError, match="id_token_malformed"):
        verify_id_token("not-a-jwt", CONFIG, nonce="n1")


def test_pkce_challenge_matches_rfc_7636_appendix_b() -> None:
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert pkce_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


async def test_ingestion_needs_a_knowledge_owner_role() -> None:
    provider, _, keystone = setup()
    body = {"collection_id": "c1", "object_ref": "obj://x"}
    async with client(keystone) as member, client(keystone) as owner:
        await sign_in(member, provider, "hr-staff")
        await sign_in(owner, provider, "owner")
        headers = {"Idempotency-Key": "k" * 16}
        refused = await member.post(
            "/admin/v1/ingestions",
            json=body,
            headers={**headers, CSRF_HEADER: member.cookies[CSRF_COOKIE]},
        )
        no_csrf = await owner.post("/admin/v1/ingestions", json=body, headers=headers)
        allowed = await owner.post(
            "/admin/v1/ingestions",
            json=body,
            headers={**headers, CSRF_HEADER: owner.cookies[CSRF_COOKIE]},
        )
        anonymous = await httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(keystone=keystone)),
            base_url="https://testserver",
        ).get("/admin/v1/ingestions/quarantine")
    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "csrf_failed"
    assert allowed.status_code == 202, allowed.text
    assert anonymous.status_code == 401


def test_config_refuses_a_short_state_key_and_a_bad_timeout() -> None:
    with pytest.raises(ValueError, match="state_key"):
        KeystoneConfig(ISSUER, CLIENT, "https://t/cb", ORG, state_key=b"short")
    with pytest.raises(ValueError, match="idle_timeout"):
        KeystoneConfig(
            ISSUER, CLIENT, "https://t/cb", ORG, state_key=b"s" * 32,
            apps={WORKSPACE: AppPolicy(timedelta(hours=9), Level.MFA)},
        )  # fmt: skip


# --- one API behind several origins (the LAN proxy gives each web app its own) ----------------
LAN_ADMIN = "https://192.168.0.127:5444/auth/callback"
LAN_CONFIG = replace(CONFIG, redirect_uris=("https://192.168.0.127:8443/auth/callback", LAN_ADMIN))


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("192.168.0.127:5444", LAN_ADMIN),
        ("192.168.0.127:8443", "https://192.168.0.127:8443/auth/callback"),
        ("testserver", CONFIG.redirect_uri),
        ("evil.test", CONFIG.redirect_uri),
        (None, CONFIG.redirect_uri),
    ],
)
def test_the_callback_follows_the_origin_only_among_configured_ones(
    host: str | None, expected: str
) -> None:
    assert LAN_CONFIG.redirect_for(host) == expected


async def test_a_sign_in_started_on_a_lan_origin_comes_back_to_it_and_completes() -> None:
    provider = FakeOidcProvider(ISSUER, CLIENT, users=USERS, next_user="hr-staff")
    store = FakeSessionStore(known_groups=KNOWN)
    keystone = Keystone(LAN_CONFIG, provider, store)
    transport = httpx.ASGITransport(app=create_app(keystone=keystone))
    async with httpx.AsyncClient(
        transport=transport, base_url="https://192.168.0.127:5444"
    ) as http:
        start = await http.get("/auth/login", params={"return_to": "/ingestion"})
        sent = parse_qs(urlparse(start.headers["location"]).query)
        assert sent["redirect_uri"] == [LAN_ADMIN]
        code, state = provider.authorize(start.headers["location"])
        done = await http.get("/auth/callback", params={"code": code, "state": state})
    assert done.status_code == 200
    assert "/ingestion" in done.text
    assert SESSION_COOKIE in done.headers.get("set-cookie", "")


async def test_a_login_cookie_naming_an_unlisted_callback_is_refused() -> None:
    provider, _, keystone = setup()
    provider.next_user = "hr-staff"
    sealed = LoginState("s", "n", "v", "/", int(time.time()), "https://evil.test/cb").seal(
        CONFIG.state_key
    )
    with pytest.raises(SignInError, match="login_state_invalid"):
        await keystone.complete_sign_in(code="c", state="s", login_cookie=sealed)


def test_several_redirect_uris_come_from_one_comma_separated_setting() -> None:
    config = keystone_config_from_env(
        {
            "UTINIX_OIDC_ISSUER": ISSUER,
            "UTINIX_OIDC_CLIENT_ID": CLIENT,
            "UTINIX_OIDC_REDIRECT_URI": f"http://127.0.0.1:8000/auth/callback, {LAN_ADMIN}",
            "UTINIX_ORG_ID": str(ORG),
        }
    )
    assert config is not None
    assert config.redirect_uri == "http://127.0.0.1:8000/auth/callback"
    assert config.redirect_uris == (LAN_ADMIN,)


async def test_a_dev_proxys_forwarded_host_picks_the_localhost_callback() -> None:
    local = "http://localhost:5174/auth/callback"
    provider, store, _ = setup()
    keystone = Keystone(replace(CONFIG, redirect_uris=(LAN_ADMIN, local)), provider, store)
    async with client(keystone) as http:
        start = await http.get(
            "/auth/login", headers={"X-Forwarded-Host": "localhost:5174, 192.168.0.127:8443"}
        )
    assert parse_qs(urlparse(start.headers["location"]).query)["redirect_uri"] == [local]
