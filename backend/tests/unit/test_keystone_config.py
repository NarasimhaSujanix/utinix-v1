"""Keystone's settings from the environment: the defaults, and what is refused at start-up (#98)."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest

from utinix.keystone import ADMIN_ROLES, CONSOLE, WORKSPACE, AppPolicy, Level
from utinix.keystone.fakes import FakeOidcProvider
from utinix.keystone.internal.oidc import pkce_challenge
from utinix_server.main import keystone_config_from_env, keystone_from_env

ORG = UUID(int=7)
ENV = {
    "UTINIX_OIDC_ISSUER": "https://idp.test/realms/utinix",
    "UTINIX_OIDC_CLIENT_ID": "utinix-api",
    "UTINIX_OIDC_REDIRECT_URI": "https://utinix.test/auth/callback",
    "UTINIX_ORG_ID": str(ORG),
}


def test_without_an_issuer_keystone_is_off() -> None:
    assert keystone_config_from_env({}) is None
    assert keystone_config_from_env({**ENV, "UTINIX_OIDC_ISSUER": ""}) is None


def test_the_defaults_are_the_strict_ones() -> None:
    config = keystone_config_from_env(ENV)
    assert config is not None
    assert config.org_id == ORG
    assert config.session_ttl == timedelta(hours=8)
    assert config.apps == {
        WORKSPACE: AppPolicy(timedelta(hours=8), Level.PASSWORD),
        CONSOLE: AppPolicy(timedelta(minutes=30), Level.MFA),
    }
    assert config.role_levels == dict.fromkeys(ADMIN_ROLES, Level.PHISHING_RESISTANT)
    assert (config.subject_claim, config.groups_claim) == ("sub", "groups")


def test_a_trailing_slash_on_the_issuer_is_dropped() -> None:
    """The ID token's `iss` must equal it exactly."""
    config = keystone_config_from_env(
        {**ENV, "UTINIX_OIDC_ISSUER": ENV["UTINIX_OIDC_ISSUER"] + "/"}
    )
    assert config is not None
    assert config.issuer == ENV["UTINIX_OIDC_ISSUER"]


@pytest.mark.parametrize(
    "name", ["UTINIX_OIDC_CLIENT_ID", "UTINIX_OIDC_REDIRECT_URI", "UTINIX_ORG_ID"]
)
def test_a_half_configured_server_names_what_is_missing(name: str) -> None:
    with pytest.raises(ValueError, match=name):
        keystone_config_from_env({k: v for k, v in ENV.items() if k != name})


def test_the_state_key_is_random_per_start_unless_it_is_set() -> None:
    first, second = keystone_config_from_env(ENV), keystone_config_from_env(ENV)
    fixed = keystone_config_from_env({**ENV, "UTINIX_STATE_KEY": "ab" * 32})
    assert first is not None
    assert second is not None
    assert fixed is not None
    assert first.state_key != second.state_key
    assert fixed.state_key == b"\xab" * 32


@pytest.mark.parametrize(
    "bad",
    [
        {"UTINIX_STATE_KEY": "ab" * 16},  # 16 bytes: too short
        {"UTINIX_STATE_KEY": "not hex"},
        {"UTINIX_ORG_ID": "kseb"},
        {"UTINIX_OIDC_ISSUER": "http://192.168.0.32:8080/realms/utinix"},  # http off loopback
        {"UTINIX_SESSION_TTL_MINUTES": "60"},  # shorter than the workspace's 8 h idle
        {"UTINIX_WORKSPACE_IDLE_MINUTES": "0"},
        {"UTINIX_ADMIN_MIN_LEVEL": "strong"},
    ],
    ids=lambda bad: next(iter(bad)),
)
def test_unsafe_or_unreadable_settings_stop_the_server(bad: dict[str, str]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - each setting has its own message
        keystone_config_from_env({**ENV, **bad})


def test_keystone_needs_a_database_for_its_sessions() -> None:
    assert keystone_from_env({}) is None
    with pytest.raises(ValueError, match="UTINIX_DATABASE_URL"):
        keystone_from_env(ENV)


async def test_the_fake_provider_refuses_an_unknown_or_used_code_as_the_real_one_does() -> None:
    """`OidcClient` says `PermissionError`; the fake used to raise `KeyError` (#98)."""
    provider = FakeOidcProvider(ENV["UTINIX_OIDC_ISSUER"], "utinix-api", {"u": {}}, "u")
    login = f"?code_challenge_method=S256&code_challenge={pkce_challenge('v')}&nonce=n&state=s"
    used, _ = provider.authorize(f"{login}&redirect_uri=cb")
    await provider.exchange_code(code=used, verifier="v", redirect_uri="cb")
    assert provider.authorize(f"{login}&redirect_uri=cb")[0] != used  # not given out again
    for code in (used, "unknown"):
        with pytest.raises(PermissionError):
            await provider.exchange_code(code=code, verifier="v", redirect_uri="cb")
