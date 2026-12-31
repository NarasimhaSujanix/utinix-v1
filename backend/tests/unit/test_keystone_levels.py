"""Keystone: sign-in levels, step-up and each app's idle sign-out (AD-SH-01, ADR 0011 10 and 12).

The provider is asked for the level an app needs, and the ID token's `acr` claim must prove it:
a weaker sign-in never opens a session that needs a stronger one.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from tests.unit.test_keystone import CONFIG, ISSUER, ORG, USERS, client, setup
from utinix.api.auth import SESSION_COOKIE
from utinix.keystone import CONSOLE, WORKSPACE, AppPolicy, Keystone, KeystoneConfig, Level
from utinix.keystone.access import default_apps, level_from_acr, level_from_name
from utinix.keystone.fakes import FakeOidcProvider
from utinix.vault.fakes import FakeSessionStore
from utinix_server.main import keystone_config_from_env


async def start(http: httpx.AsyncClient, **params: str) -> httpx.Response:
    return await http.get("/auth/login", params=params)


def asked(response: httpx.Response) -> dict[str, list[str]]:
    return parse_qs(urlparse(response.headers["location"]).query)


async def finish(
    http: httpx.AsyncClient, provider: FakeOidcProvider, user: str, acr: object, **params: str
) -> httpx.Response:
    provider.users[user] = {**USERS[user], "acr": acr}
    provider.next_user = user
    begun = await start(http, **params)
    code, state = provider.authorize(begun.headers["location"])
    return await http.get("/auth/callback", params={"code": code, "state": state})


async def test_the_workspace_asks_for_a_password_and_the_console_for_a_second_factor() -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        chat = await start(http)
        console = await start(http, app="console")
    assert asked(chat)["acr_values"] == ["pwd"]
    assert asked(console)["acr_values"] == ["mfa"]
    assert "max_age" not in asked(chat)


async def test_the_console_always_asks_who_is_signing_in() -> None:
    """The chat's provider session must not carry an employee into the console's sign-in."""
    _, _, keystone = setup()
    async with client(keystone) as http:
        chat = await start(http)
        console = await start(http, app="console")
        stepped_up = await start(http, app="console", level="phr")
    assert "prompt" not in asked(chat)
    assert asked(console)["prompt"] == ["login"]
    assert asked(stepped_up)["prompt"] == ["login"]


async def test_the_workspace_takes_a_password_only_sign_in() -> None:
    provider, store, keystone = setup()
    async with client(keystone) as http:
        done = await finish(http, provider, "hr-staff", "pwd")
        me = await http.get("/api/v1/me")
    assert done.status_code == 200
    assert store.sessions
    assert me.json()["flags"]["level"] == "pwd"


async def test_a_security_key_step_up_asks_for_a_fresh_proof() -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        begun = await start(http, app="console", level="phr")
    assert asked(begun)["acr_values"] == ["phr"]
    assert asked(begun)["max_age"] == ["0"]  # no earlier sign-in at the provider counts


async def test_a_step_up_never_lowers_the_apps_minimum() -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        begun = await start(http, app="console", level="pwd")
    assert asked(begun)["acr_values"] == ["mfa"]


@pytest.mark.parametrize("params", [{"app": "nope"}, {"level": "high"}, {"level": "2"}])
async def test_an_unknown_app_or_level_is_a_400(params: dict[str, str]) -> None:
    _, _, keystone = setup()
    async with client(keystone) as http:
        begun = await start(http, **params)
    assert begun.status_code == 400
    assert begun.json()["code"] == "sign_in_option_unknown"


@pytest.mark.parametrize("acr", ["pwd", "1", "0", None, "gold", 2])
async def test_a_sign_in_weaker_than_asked_gets_no_session(acr: object) -> None:
    provider, store, keystone = setup()
    async with client(keystone) as http:
        done = await finish(http, provider, "hr-staff", acr, app="console")
    assert done.status_code == 401
    assert done.json()["code"] == "stronger_sign_in_required"
    assert not store.sessions


@pytest.mark.parametrize(("acr", "level"), [("mfa", "mfa"), ("2", "mfa"), ("phr", "phr")])
async def test_me_shows_the_app_and_the_level_proved(acr: str, level: str) -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await finish(http, provider, "hr-staff", acr)
        me = await http.get("/api/v1/me")
    assert me.json()["flags"]["app"] == "workspace"
    assert me.json()["flags"]["level"] == level


async def test_a_password_only_app_accepts_any_sign_in() -> None:
    provider = FakeOidcProvider(ISSUER, CONFIG.client_id, users=dict(USERS))
    store = FakeSessionStore(known_groups=frozenset({"hr"}))
    relaxed = {WORKSPACE: AppPolicy(timedelta(hours=8), Level.PASSWORD)}
    keystone = Keystone(replace(CONFIG, apps=relaxed), provider, store)
    async with client(keystone) as http:
        done = await finish(http, provider, "hr-staff", None)
        me = await http.get("/api/v1/me")
    assert done.status_code == 200
    assert me.json()["flags"]["level"] == "pwd"


async def test_the_console_signs_out_after_30_idle_minutes_and_the_workspace_after_8_hours() -> (
    None
):
    provider, store, keystone = setup()
    async with client(keystone) as console, client(keystone) as workspace:
        await finish(console, provider, "hr-staff", "mfa", app="console")
        await finish(workspace, provider, "hr-staff", "mfa")
        store.now += timedelta(minutes=31)
        assert (await console.get("/api/v1/me")).status_code == 401
        me = await workspace.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["flags"]["app"] == "workspace"
    idle = sorted(sign_in.idle_timeout for sign_in, _, _ in store.sessions.values())
    assert idle == [timedelta(minutes=30), timedelta(hours=8)]


async def test_a_session_id_with_its_app_or_level_changed_finds_no_session() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await finish(http, provider, "hr-staff", "mfa")
        token = http.cookies[SESSION_COOKIE]
        assert token.endswith("~workspace~mfa")
        replies: list[int] = []
        for value in (
            token,
            token.replace("~mfa", "~phr"),
            token.replace("~workspace", "~console"),
        ):
            http.cookies.clear()
            http.cookies.set(SESSION_COOKIE, value)
            replies.append((await http.get("/api/v1/me")).status_code)
    assert replies == [200, 401, 401]  # the untouched id still works


def test_acr_names_and_numbers_map_to_levels() -> None:
    assert level_from_acr("phr") is Level.PHISHING_RESISTANT
    assert level_from_acr("3") is Level.PHISHING_RESISTANT
    assert level_from_acr("0") is None
    assert level_from_acr("") is None
    assert level_from_acr(3) is None
    assert level_from_name("mfa") is Level.MFA
    with pytest.raises(ValueError, match="pwd, mfa or phr"):
        level_from_name("2")


def test_the_console_refuses_a_password_only_minimum() -> None:
    weak = {**default_apps(), CONSOLE: AppPolicy(timedelta(minutes=30), Level.PASSWORD)}
    with pytest.raises(ValueError, match="second factor"):
        KeystoneConfig(ISSUER, "c", "https://t/cb", ORG, state_key=b"s" * 32, apps=weak)


def test_the_chat_needs_a_password_and_the_console_a_second_factor_by_default() -> None:
    config = keystone_config_from_env(
        {
            "UTINIX_OIDC_ISSUER": ISSUER,
            "UTINIX_OIDC_CLIENT_ID": "c",
            "UTINIX_OIDC_REDIRECT_URI": "https://t/cb",
            "UTINIX_ORG_ID": str(ORG),
        }
    )
    assert config is not None
    assert config.apps[WORKSPACE] == AppPolicy(timedelta(hours=8), Level.PASSWORD)
    assert config.apps[CONSOLE] == AppPolicy(timedelta(minutes=30), Level.MFA)
    assert default_apps()[WORKSPACE].min_level is Level.PASSWORD
    assert default_apps()[CONSOLE].min_level is Level.MFA


def test_each_apps_idle_and_minimum_come_from_the_environment() -> None:
    base = {
        "UTINIX_OIDC_ISSUER": ISSUER,
        "UTINIX_OIDC_CLIENT_ID": "c",
        "UTINIX_OIDC_REDIRECT_URI": "https://t/cb",
        "UTINIX_ORG_ID": str(ORG),
    }
    config = keystone_config_from_env(
        {**base, "UTINIX_WORKSPACE_MIN_LEVEL": "mfa", "UTINIX_CONSOLE_IDLE_MINUTES": "15"}
    )
    assert config is not None
    assert config.apps[WORKSPACE] == AppPolicy(timedelta(hours=8), Level.MFA)
    assert config.apps[CONSOLE] == AppPolicy(timedelta(minutes=15), Level.MFA)
    with pytest.raises(ValueError, match="second factor"):
        keystone_config_from_env({**base, "UTINIX_CONSOLE_MIN_LEVEL": "pwd"})
